from pathlib import Path
from unittest.mock import patch
import json,os,shutil,sys,tempfile,unittest

if __package__:
    from ._fixture_env import fixture_env
else:
    from _fixture_env import fixture_env

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'plugins/toolbox-manager'))
from toolbox.antigravity import AntigravityManager,ResourceCatalog,Bridge,installed_bridge,native_rows,NATIVE_SCHEMA,PUBLIC_SOURCE,INTERNAL_SOURCE
from toolbox.storage import atomic_json,tree_digest,ToolboxError
from toolbox.cli import parser,dispatch
from toolbox.manager import Manager


class FakeBridge:
    def __init__(self):self.items=[];self.calls=[];self.error=None;self.validation=True;self.lose_response=False;self.apply=True
    def call(self,action,target=None,request_id=None):
        self.calls.append((action,target,request_id))
        if action=='health':return {'cli_available':True}
        if action=='validate':return {'valid':self.validation,'diagnostic':'synthetic validation'}
        if action=='list':
            if self.error:raise ToolboxError(self.error)
            return [dict(row) for row in self.items]
        if self.apply:
            if action=='install':
                manifest=json.loads((Path(target)/'plugin.json').read_text(encoding='utf8'))
                self.items=[p for p in self.items if p['name']!=manifest['name']]+[{'name':manifest['name'],'version':manifest['version'],'enabled':True}]
            if action=='uninstall':self.items=[p for p in self.items if p['name']!=target]
            if action in {'enable','disable'}:
                for row in self.items:
                    if row['name']==target:row['enabled']=action=='enable'
        if self.lose_response:raise ToolboxError('synthetic lost response')
        return {'state':'command_succeeded_readback_required'}


class ResourceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.base=Path(self.temp.name);self.repo=self.base/'resources';self.home=self.base/'manager';self.bridge=FakeBridge()
        plugin=self.repo/'plugins/alpha';plugin.mkdir(parents=True)
        atomic_json(plugin/'plugin.json',{'$schema':NATIVE_SCHEMA,'name':'alpha','version':'1.0.0','displayName':'示例工具','description':'用于合成测试的功能简介'})
        self.index={'schema_version':1,'target':'antigravity','format':'repository-resource-index','packages':[{'id':'alpha','kind':'native-plugin','title':'fallback','description':'fallback','version':'1.0.0','path':'plugins/alpha','platforms':['windows','linux','darwin'],'sha256':tree_digest(plugin)}]}
        atomic_json(self.repo/'catalog/catalog.json',self.index)
        self.manager=AntigravityManager(ROOT,self.home,self.repo,bridge=self.bridge)

    def test_listing_joins_native_state_and_preserves_installed_only_packages(self):
        self.bridge.items=[{'name':'alpha','version':'0.9.0','enabled':False},{'name':'outside','version':'2.0.0','enabled':True}]
        result=self.manager.list();row=result['plugins'][0]
        self.assertEqual(row['display_name'],'示例工具');self.assertIn('功能简介',row['summary'])
        self.assertTrue(row['installed']);self.assertFalse(row['version_matches']);self.assertFalse(row['enabled'])
        self.assertEqual(result['installed_only'][0]['id'],'outside');self.assertEqual(len(self.manager.list('示例')['plugins']),1)

    def test_empty_native_list_is_distinct_from_cli_failure(self):
        self.assertEqual(self.manager.installed()['plugins'],[])
        self.bridge.error='CLI unavailable';result=self.manager.list()
        self.assertFalse(result['inventory']['available']);self.assertIsNone(result['plugins'][0]['installed']);self.assertIsNone(result['inventory']['plugins'])

    def test_catalog_failure_does_not_hide_real_installed_inventory(self):
        self.bridge.items=[{'name':'alpha','version':'1.0.0'}]
        (self.repo/'plugins/alpha/plugin.json').write_text('{}',encoding='utf8')
        result=self.manager.installed();self.assertTrue(result['available']);self.assertEqual(len(result['plugins']),1);self.assertTrue(result['catalog_warning'])

    def test_invalid_native_inventory_is_not_zero(self):
        for value in ({'error':'failed'},None,[{}],[{'name':'same'},{'name':'same'}]):
            with self.assertRaises(ToolboxError):native_rows(value)

    def test_catalog_rejects_identity_hash_path_and_duplicate_conflicts(self):
        self.assertTrue(ResourceCatalog(self.repo).verify()['valid'])
        self.index['packages'].append(dict(self.index['packages'][0]));atomic_json(self.repo/'catalog/catalog.json',self.index)
        with self.assertRaises(ToolboxError):ResourceCatalog(self.repo)
        self.index['packages'].pop();self.index['packages'][0]['path']='../escape';atomic_json(self.repo/'catalog/catalog.json',self.index)
        with self.assertRaises(ToolboxError):ResourceCatalog(self.repo)

    def test_selected_repository_configuration_is_separate_and_retains_state(self):
        atomic_json(self.home/'state.json',{'schema_version':1,'plugins':{},'services':{}})
        before=(self.home/'state.json').read_bytes();result=self.manager.set_repository(self.repo)
        self.assertEqual(result['source'],PUBLIC_SOURCE);self.assertFalse(result['native_marketplace_registered'])
        self.assertEqual((self.home/'state.json').read_bytes(),before)
        self.assertTrue(AntigravityManager(ROOT,self.home,bridge=self.bridge).repo.samefile(self.repo))

    def test_prepare_only_never_installs_native_package(self):
        result=self.manager.change('install','alpha','prepare',prepare_only=True)
        self.assertEqual(result['state'],'prepared');self.assertFalse(result['native_registered']);self.assertEqual(self.bridge.items,[])
        self.assertEqual(self.manager.change('install','alpha','prepare',prepare_only=True),result)
        self.assertFalse(any(c[0]=='install' for c in self.bridge.calls))

    def test_native_validation_failure_stops_before_install(self):
        self.bridge.validation=False
        with self.assertRaisesRegex(ToolboxError,'validation failed'):self.manager.change('install','alpha','invalid')
        self.assertFalse(any(c[0]=='install' for c in self.bridge.calls))

    def test_install_and_update_use_validated_native_install_and_readback(self):
        first=self.manager.change('install','alpha','install-1');self.assertEqual(first['state'],'completed')
        repeated=self.manager.change('install','alpha','install-1');self.assertEqual(repeated['state'],'completed')
        self.assertEqual(sum(c[0]=='install' for c in self.bridge.calls),1)
        self.assertEqual(self.manager.change('update','alpha','update-1')['state'],'completed')
        self.assertEqual(self.manager.verify('alpha')['native_registered'],True)

    def test_lost_response_reconciles_without_mutation_replay(self):
        self.bridge.lose_response=True
        result=self.manager.change('install','alpha','lost');self.assertEqual(result['state'],'completed')
        self.manager.change('install','alpha','lost');self.assertEqual(sum(c[0]=='install' for c in self.bridge.calls),1)

    def test_unknown_operation_blocks_new_ids_and_retries_are_read_only(self):
        self.bridge.lose_response=True;self.bridge.apply=False
        self.assertEqual(self.manager.change('install','alpha','unknown')['state'],'unknown')
        self.manager.change('install','alpha','unknown')
        with self.assertRaisesRegex(ToolboxError,'UNKNOWN_OPERATION'):self.manager.change('install','alpha','another')
        self.assertEqual(sum(c[0]=='install' for c in self.bridge.calls),1)

    def test_completed_receipt_does_not_reinstall_after_external_uninstall(self):
        self.manager.change('install','alpha','done');self.bridge.items=[]
        historical=self.manager.operation('done');self.assertEqual(historical['state'],'completed');self.assertFalse(historical['current_matches'])
        self.assertEqual(sum(c[0]=='install' for c in self.bridge.calls),1)

    def test_enable_disable_uninstall_read_real_list(self):
        self.bridge.items=[{'name':'outside','version':'1.0.0','enabled':True}]
        self.assertEqual(self.manager.change('disable','outside','disable')['state'],'completed')
        self.assertFalse(self.manager.installed()['plugins'][0]['enabled'])
        self.assertEqual(self.manager.change('enable','outside','enable')['state'],'completed')
        self.assertEqual(self.manager.change('uninstall','outside','remove')['state'],'completed')
        self.assertEqual(self.manager.installed()['plugins'],[])

    def test_request_conflict_and_missing_stable_id_are_rejected(self):
        with self.assertRaises(ToolboxError):self.manager.change('install','alpha',None)
        self.manager.change('install','alpha','same')
        with self.assertRaisesRegex(ToolboxError,'CONFLICT'):self.manager.change('disable','alpha','same')

    @unittest.skipUnless(shutil.which('git'),'Git required')
    def test_refresh_verifies_git_export_and_preserves_checkout_and_install_state(self):
        self.manager.git(['init','-b','main']);self.manager.git(['add','.'])
        self.manager.git(['-c','user.name=Toolbox Test','-c','user.email=test@example.invalid','commit','-m','fixture'])
        self.manager.git(['remote','add','origin',PUBLIC_SOURCE])
        self.manager.git(['config','url.'+self.repo.as_posix()+'.insteadOf',PUBLIC_SOURCE])
        state=self.home/'state.json';atomic_json(state,{'plugins':{'codex':'unchanged'}});before=state.read_bytes()
        result=self.manager.refresh();self.assertTrue(ResourceCatalog(result['snapshot_repo']).verify()['valid'])
        self.manager.source=INTERNAL_SOURCE
        self.manager.git(['config','url.'+self.repo.as_posix()+'.insteadOf',INTERNAL_SOURCE])
        internal=self.manager.refresh();self.assertEqual(internal['commit'],result['commit'])
        self.assertFalse(result['installed_changed']);self.assertEqual(state.read_bytes(),before)
        self.assertEqual(self.manager.git(['status','--porcelain']),'')


class OptionalTests(unittest.TestCase):
    def render_widgets_without_opening_windows(self,available,platform='codex',use_factory=False):
        from toolbox import gui
        nodes=[]
        class Variable:
            def __init__(self,value=None,**kwargs):self.value=value
            def get(self):return self.value
            def set(self,value):self.value=value
            def trace_add(self,*args):pass
        class Widget:
            def __init__(self,*args,**kwargs):
                self.options=kwargs
                self.parent=args[0] if args else None
                self.pages=[]
                self.selected=None
                self.timers=[]
                nodes.append(self)
            def pack(self,**kwargs):pass
            def grid(self,**kwargs):pass
            def configure(self,**kwargs):self.options.update(kwargs)
            def add(self,page,**kwargs):self.pages.append((page,kwargs))
            def select(self,page):self.selected=page
            def set(self,*args):pass
            def yview(self,*args):pass
            def insert(self,*args):pass
            def delete(self,*args):pass
            def bind(self,*args):pass
            def title(self,*args):pass
            def geometry(self,*args):pass
            def minsize(self,*args):pass
            def protocol(self,*args):pass
            def after(self,*args):self.timers.append(args)
            def mainloop(self):pass
        def default_root():
            if use_factory:raise AssertionError('Default Tk constructor must not run with an explicit root factory')
            return Widget()
        with tempfile.TemporaryDirectory() as temp:
            with patch('toolbox.antigravity.installed_bridge',return_value={} if available else None), \
                 patch.object(gui.tk,'Tk',default_root),patch.object(gui.tk,'StringVar',Variable),patch.object(gui.tk,'BooleanVar',Variable),patch.object(gui.tk,'Text',Widget):
                with patch.multiple(gui.ttk,**{name:Widget for name in ('Frame','Label','Notebook','Scrollbar','Entry','Button','Checkbutton')}):
                    gui.launch(ROOT,Path(temp)/'manager',platform,root_factory=Widget if use_factory else None)
        return nodes

    def test_gui_uses_explicit_root_factory_without_calling_default(self):
        nodes=self.render_widgets_without_opening_windows(False,use_factory=True)
        self.assertIn('安装 / 更新',[node.options.get('text') for node in nodes])

    def test_gui_hides_optional_controls_without_hiding_codex_install(self):
        nodes=self.render_widgets_without_opening_windows(False)
        texts=[w.options.get('text','') for w in nodes]
        self.assertFalse(any('反重力' in text for text in texts));self.assertIn('安装 / 更新',texts);self.assertIn('查询目录',texts)
        notebook=next(node for node in nodes if node.pages)
        self.assertEqual([opts['text'] for _,opts in notebook.pages],['Codex插件','AGENTS.md'])
        self.assertIn('读取状态与差异',texts)

    def test_gui_shows_independent_native_and_codex_controls(self):
        nodes=self.render_widgets_without_opening_windows(True,'antigravity')
        buttons={w.options['text']:w.options for w in nodes if 'text' in w.options}
        self.assertIn('反重力资源目录',buttons);self.assertIn('反重力已安装',buttons)
        self.assertEqual(buttons['启动服务']['state'],'normal');self.assertEqual(buttons['反重力卸载']['state'],'normal')
        notebook=next(node for node in nodes if node.pages)
        pages={opts['text']:page for page,opts in notebook.pages}
        self.assertEqual(list(pages),['Codex插件','反重力插件','AGENTS.md'])
        self.assertIs(notebook.selected,pages['反重力插件'])
        for label, tab in [('启动服务','Codex插件'),('反重力卸载','反重力插件'),('应用编辑结果','AGENTS.md')]:
            widget=next(node for node in nodes if node.options.get('text')==label)
            ancestor=widget
            while ancestor.parent is not notebook:
                ancestor=ancestor.parent
            self.assertIs(ancestor,pages[tab])
        self.assertEqual(buttons['应用编辑结果']['state'],'disabled')

    def test_optional_cli_features_hidden_without_bridge_and_bridge_remains_in_codex_catalog(self):
        with tempfile.TemporaryDirectory() as temp,fixture_env({'CODEX_HOME':temp}):
            # A source catalog containing the bridge is not an installation.
            self.assertIsNone(installed_bridge(ROOT,Path(temp)/'manager'))
            help_text=parser(False).format_help();self.assertNotIn('--platform',help_text);self.assertNotIn('antigravity',help_text.lower());self.assertNotIn('uninstall',help_text)
            args=parser(False).parse_args(['--repo',str(ROOT),'--home',str(Path(temp)/'manager'),'list','--query','antigravity-bridge'])
            result=dispatch(args);self.assertEqual(result['plugins'][0]['id'],'antigravity-bridge')
            manager=Manager(ROOT,Path(temp)/'manager')
            if os.name=='nt':
                self.assertEqual(manager.plan('antigravity-bridge')['plugin'],'antigravity-bridge')
            else:
                with self.assertRaisesRegex(ToolboxError,'Unsupported platform for antigravity-bridge'):
                    manager.plan('antigravity-bridge')
            self.assertFalse((Path(temp)/'manager').exists())

    def test_prepared_but_not_native_installed_does_not_enable_extension(self):
        with tempfile.TemporaryDirectory() as temp,fixture_env({'CODEX_HOME':temp}):
            home=Path(temp)/'manager';atomic_json(home/'state.json',{'plugins':{'antigravity-bridge':{'version':'0.1.2','native_registered':False}}})
            self.assertIsNone(installed_bridge(ROOT,home))

    def test_verified_enabled_native_bridge_enables_optional_features(self):
        with tempfile.TemporaryDirectory() as temp,fixture_env({'CODEX_HOME':temp}):
            root=Path(temp);source=ROOT/'plugins/antigravity-bridge';manifest=json.loads((source/'plugin.json').read_text(encoding='utf8'))
            cache=root/'plugins/cache/codex-toolbox/antigravity-bridge'/manifest['version'];shutil.copytree(source,cache,ignore=shutil.ignore_patterns('__pycache__'))
            config=root/'config.toml';config.write_text('[plugins."antigravity-bridge@codex-toolbox"]\nenabled = true\n',encoding='utf8')
            self.assertTrue(installed_bridge(ROOT,root/'manager')['root'].samefile(cache))
            self.assertIn('--platform',parser(True).format_help())
            config.write_text('[plugins."antigravity-bridge@codex-toolbox"]\nenabled = false\n',encoding='utf8')
            self.assertIsNone(installed_bridge(ROOT,root/'manager'))


if __name__=='__main__':unittest.main()
