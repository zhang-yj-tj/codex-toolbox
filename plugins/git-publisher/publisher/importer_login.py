"""Use the verified installed importer for its referenced Gogs credential."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys


def open_importer_login(home=None, request_id=None):
    from .ui import load_launcher
    launcher = load_launcher()
    unavailable = {'state':'interaction_required','window_requested':True,'window_opened':False,
                   'authentication_required':True,'business_replayed':False,'error_code':'IMPORTER_LOGIN_UNAVAILABLE'}
    try:
        toolbox_home = launcher._toolbox_home()
        saved = launcher._read(toolbox_home / 'state.json', {}).get('plugins', {}).get('plugin-importer')
        if not isinstance(saved,dict) or saved.get('native_registered') is not True:
            return unavailable
        version = saved.get('version','')
        if not re.fullmatch(r'\d+\.\d+\.\d+',version) or tuple(map(int,version.split('.'))) < (0,3,8):
            return {**unavailable,'error_code':'IMPORTER_UPDATE_REQUIRED'}
        expected = saved.get('source_sha256','')
        if not re.fullmatch(r'[a-f0-9]{64}',expected) or saved.get('native_marketplace') != 'codex-toolbox':
            return unavailable
        codex_home = launcher._codex_home()
        import tomllib
        config = tomllib.loads(launcher._file(codex_home / 'config.toml').read_text(encoding='utf-8-sig'))
        if config.get('plugins',{}).get('plugin-importer@codex-toolbox',{}).get('enabled') is not True:
            return unavailable
        root = launcher._path(codex_home / 'plugins/cache/codex-toolbox/plugin-importer' / version)
        if not isinstance(saved.get('native_installed_path'),str) or launcher._path(saved['native_installed_path']) != root:
            return unavailable
        manifest = launcher._read(launcher._file(root / 'plugin.json'))
        if manifest.get('name') != 'plugin-importer' or manifest.get('version') != version or launcher._tree_digest(root) != expected:
            return unavailable
        launcher._file(root / 'interaction_launcher.py')
        entry = launcher._file(root / 'main.py')
        environment = dict(os.environ, TOOLBOX_HOME=str(toolbox_home))
        command = [sys.executable,'-X','utf8','-B',str(entry),'login']
        if request_id:
            command += ['--request-id',request_id]
        result = subprocess.run(command,
                                stdin=subprocess.DEVNULL,capture_output=True,cwd=root,env=environment,
                                timeout=45,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if result.returncode:
            return {**unavailable,'state':'failed','error_code':'IMPORTER_LOGIN_FAILED'}
        value = json.loads(result.stdout)
        if not isinstance(value,dict) or not isinstance(value.get('window_opened'),bool):
            return {**unavailable,'state':'unknown','error_code':'IMPORTER_LOGIN_RESPONSE_UNKNOWN'}
        keys={'state','window_opened','window_requested','interaction_id','configured','reused','error_code'}
        public={key:value[key] for key in keys if key in value}
        if value.get('automatic_retry') is False:
            public['automatic_retry']=False
        observed=value.get('last_observed')
        if value.get('error_code')=='INTERACTION_STATE_BUSY' and isinstance(observed,dict):
            public['last_observed']={key:observed[key] for key in ('state','window_opened','updated','error_code') if key in observed}
        return {**public,
                'authentication_required':value.get('configured') is not True,'business_replayed':False,
                'login_plugin':'plugin-importer'}
    except subprocess.TimeoutExpired:
        return {**unavailable,'state':'unknown','error_code':'IMPORTER_LOGIN_RESPONSE_TIMEOUT'}
    except (OSError,ValueError,TypeError,AttributeError):
        return unavailable
