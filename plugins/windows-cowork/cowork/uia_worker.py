"""Process-isolated facade over the pinned Windows-MCP UIA implementation.

No input, clipboard, focus or global Desktop tool is exposed here. Native
Edit/Button controls use the broker's bounded messages instead of UIA proxies.
"""
from pathlib import Path
from collections import deque
import ctypes, hashlib, json, os, sys, types,threading
from ctypes import wintypes as w


def observation():
    result=[]
    def run():
        from cowork.backend import Desktops
        u=Desktops().api();u.SetThreadDesktop.argtypes=[w.HANDLE];u.SetThreadDesktop.restype=w.BOOL
        desk=u.OpenInputDesktop(0,False,0x41)
        try:
            if desk and u.SetThreadDesktop(desk):result.append(observe_current())
        finally:
            if desk:u.CloseDesktop(desk)
    thread=threading.Thread(target=run,daemon=True);thread.start();thread.join(3)
    if not result:raise ValueError('INPUT_OBSERVATION_UNAVAILABLE')
    return result[0]


def observe_current():
    u=ctypes.WinDLL('user32');u.GetForegroundWindow.restype=w.HWND
    class Point(ctypes.Structure):_fields_=[('x',w.LONG),('y',w.LONG)]
    class Input(ctypes.Structure):_fields_=[('size',w.UINT),('tick',w.DWORD)]
    point=Point();value=Input(ctypes.sizeof(Input),0)
    u.GetCursorPos(ctypes.byref(point));u.GetLastInputInfo(ctypes.byref(value))
    from cowork.backend import Desktops
    return {'foreground':u.GetForegroundWindow(),'cursor':(point.x,point.y),'input':value.tick,'desktop':Desktops().input()}


def main(args):
    from cowork.backend import Desktops, plain
    if args['op']=='action' and args['mode']=='shared':raise ValueError('SHARED_UIA_WRITE_UNSAFE')
    u=Desktops().api()
    u.SetThreadDesktop.argtypes=[w.HANDLE];u.SetThreadDesktop.restype=w.BOOL
    u.GetForegroundWindow.restype=w.HWND
    u.GetAncestor.argtypes=[w.HWND,w.UINT];u.GetAncestor.restype=w.HWND
    u.IsWindow.argtypes=[w.HWND];u.IsWindow.restype=w.BOOL
    u.GetWindowThreadProcessId.argtypes=[w.HWND,ctypes.POINTER(w.DWORD)]
    u.GetClassNameW.argtypes=[w.HWND,w.LPWSTR,ctypes.c_int]
    u.GetWindowTextW.argtypes=[w.HWND,w.LPWSTR,ctypes.c_int]
    name=args['desktop']
    import re
    if not name or '\\' in name or '/' in name or name.lower() in ('winlogon','disconnect'):
        raise ValueError('DESKTOP_NOT_ALLOWED')
    if args['mode']=='private' and not re.fullmatch('cw_[a-f0-9]{32}',name):raise ValueError('PRIVATE_DESKTOP_NOT_OWNED')
    desk=u.OpenDesktopW(name,0,False,0xc3)
    if not desk or not u.SetThreadDesktop(desk):raise ValueError('DESKTOP_UNAVAILABLE')
    try:
        target=args['target'];hwnd=target['hwnd'];pid=w.DWORD()
        u.GetWindowThreadProcessId(hwnd,ctypes.byref(pid))
        title=ctypes.create_unicode_buffer(1024);u.GetWindowTextW(hwnd,title,len(title))
        cls=ctypes.create_unicode_buffer(1024);u.GetClassNameW(hwnd,cls,len(cls))
        k=ctypes.WinDLL('kernel32',use_last_error=True)
        k.OpenProcess.argtypes=[w.DWORD,w.BOOL,w.DWORD];k.OpenProcess.restype=w.HANDLE
        k.GetProcessTimes.argtypes=[w.HANDLE,*([ctypes.POINTER(w.FILETIME)]*4)]
        k.CloseHandle.argtypes=[w.HANDLE]
        process=k.OpenProcess(0x1000,False,pid.value);times=[w.FILETIME() for _ in range(4)]
        try:
            if not process or not k.GetProcessTimes(process,*[ctypes.byref(t) for t in times]):raise ValueError('WINDOW_IDENTITY_UNAVAILABLE')
            started=(times[0].dwHighDateTime<<32)|times[0].dwLowDateTime
        finally:
            if process:k.CloseHandle(process)
        identity=hashlib.sha256(f'{hwnd}|{pid.value}|{started}|{cls.value}'.encode()).hexdigest()
        if not u.IsWindow(hwnd) or identity!=target['identity'] or title.value!=target['title']:raise ValueError('STALE_WINDOW')
        def guard():
            if args['op']=='action' and args['mode']=='shared' and u.GetAncestor(u.GetForegroundWindow(),3)==u.GetAncestor(hwnd,3):raise ValueError('USER_ACTIVE_WINDOW')
        guard()
        # Prepare a package-local COM cache before importing comtypes.client;
        # never write generated code into the immutable marketplace package.
        vendor=Path(__file__).resolve().parents[1]/'vendor';sys.path.insert(0,str(vendor))
        cache=plain(args['cache']);cache.mkdir(parents=True,exist_ok=True)
        import comtypes
        gen=types.ModuleType('comtypes.gen');gen.__path__=[str(cache)];gen.__file__=str(cache/'__init__.py')
        sys.modules['comtypes.gen']=gen;comtypes.gen=gen
        import comtypes.client
        comtypes.client.gen_dir=str(cache)
        from windows_mcp import uia
        import windows_mcp.uia.comtypes_cache as cc
        cc._LOCK_PATH=str(cache/'generation.lock');cc._LOCK_TIMEOUT_SECONDS=8
        def elements(maximum):
            root=uia.ControlFromHandle(hwnd);pending=deque([root]);count=0
            while pending and count<maximum:
                node=pending.popleft();count+=1;yield node
                # Walk siblings incrementally, not GetChildren()'s unbounded list.
                child=node.GetFirstChildControl()
                while child and len(pending)+count<maximum:
                    pending.append(child);child=child.GetNextSiblingControl()
        patterns={'set_value':'ValuePattern','invoke':'InvokePattern','toggle':'TogglePattern','select':'SelectionItemPattern',
                  'expand':'ExpandCollapsePattern','collapse':'ExpandCollapsePattern','set_range':'RangeValuePattern','scroll':'ScrollPattern'}
        def get(node,action):return node.GetPattern(getattr(uia.PatternId,patterns[action]))
        def runtime(node):return ','.join(map(str,node.GetRuntimeId()))
        def native(node):
            cls=node.ClassName.lower()
            return node.NativeWindowHandle and (cls in ('edit','button') or cls.startswith(('richedit','windowsforms10.edit','windowsforms10.button')))
        if args['op']=='snapshot':
            result=[];maximum=args.get('max_nodes',150);visited=0
            for node in elements(maximum):
                visited+=1
                if native(node):continue  # broker merges its safe Win32 nodes
                password=node.IsPassword;value=None;actions=[]
                for action in patterns:
                    pattern=get(node,action)
                    if pattern is None:continue
                    if action in ('set_value','set_range') and pattern.IsReadOnly:continue
                    actions.append(action)
                    if action=='set_value' and not password:value=str(pattern.Value)[:1200]
                result.append({'name':'[PROTECTED]' if password else node.Name[:1200],'class':node.ClassName,
                    'automation_id':node.AutomationId,'control_type':node.ControlTypeName,'enabled':node.IsEnabled,
                    'is_password':password,'value':'[PROTECTED]' if password else value,'patterns':actions,'backend':'windows-mcp-uia',
                    'locator':{'kind':'windows-mcp-uia','runtime':runtime(node),'automation_id':node.AutomationId,
                               'type':node.ControlType,'name':'' if password else node.Name}})
            return {'nodes':result,'upstream':'Windows-MCP@b4733e65','truncated':visited>=maximum}
        expected=args['node'];loc=expected['locator'];found=None
        for node in elements(1000):
            if runtime(node)==loc['runtime']:found=node;break
        if found is None or found.AutomationId!=loc['automation_id'] or found.ControlType!=loc['type'] or (not expected['is_password'] and found.Name!=loc['name']):raise ValueError('STALE_ELEMENT')
        if native(found):raise ValueError('NATIVE_PATTERN_ROUTE_REQUIRED')
        if not found.IsEnabled:raise ValueError('ELEMENT_DISABLED')
        action=args['action'];pattern=get(found,action)
        if pattern is None:raise ValueError('BACKGROUND_PATTERN_UNSUPPORTED')
        if action in ('set_value','set_range') and pattern.IsReadOnly:raise ValueError('ELEMENT_READONLY')
        guard();args['_may_have_run']=True
        if action=='set_value':pattern.SetValue(args['text'],waitTime=0)
        elif action=='set_range':pattern.SetValue(args['number'],waitTime=0)
        elif action=='scroll':pattern.Scroll(args['horizontal'],args['vertical'],waitTime=0)
        else:getattr(pattern,{'invoke':'Invoke','toggle':'Toggle','select':'Select','expand':'Expand','collapse':'Collapse'}[action])(waitTime=0)
        return {'provider_returned':True,'value_matches':action=='set_value' and not expected['is_password'] and pattern.Value==args['text'],
                'application_result_requires_readback':action!='set_value' or expected['is_password'],'upstream':'Windows-MCP@b4733e65'}
    finally:u.CloseDesktop(desk)


if __name__=='__main__':
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    args={};before=observation()
    try:
        args=json.loads(sys.stdin.buffer.read(1000001));data=main(args)
        answer={'ok':True,'data':data}
    except Exception as error:
        code=str(error) if isinstance(error,ValueError) else 'WINDOWS_MCP_UIA_PROVIDER_ERROR'
        if not code.isupper() or len(code)>100:code='WINDOWS_MCP_UIA_PROVIDER_ERROR'
        answer={'ok':False,'error':code,'mutation_may_have_run':bool(args.get('_may_have_run'))}
    after=observation();activity=after['input']!=before['input'];focus=after['foreground']!=before['foreground'];cursor=after['cursor']!=before['cursor']
    answer.update(desktop_changed=after['desktop']!=before['desktop'],foreground_changed=focus,cursor_changed=cursor,input_activity_observed=activity,possible_interference=(focus or cursor) and not activity)
    print(json.dumps(answer,ensure_ascii=True))
