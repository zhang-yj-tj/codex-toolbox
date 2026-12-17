from pathlib import Path
from collections import deque
import ctypes,json,sys,types
root=Path(sys.argv[1]);cache=Path(sys.argv[2]);cache.mkdir(parents=True,exist_ok=True)
sys.path.insert(0,str(root/'vendor'))
import comtypes
gen=types.ModuleType('comtypes.gen');gen.__path__=[str(cache)];gen.__file__=str(cache/'__init__.py');sys.modules['comtypes.gen']=gen;comtypes.gen=gen
import comtypes.client
comtypes.client.gen_dir=str(cache)
from windows_mcp import uia
import windows_mcp.uia.comtypes_cache as cc
cc._LOCK_PATH=str(cache/'generation.lock')
ctypes.windll.user32.FindWindowW.restype=ctypes.c_void_p
hwnd=ctypes.windll.user32.FindWindowW('Shell_TrayWnd',None)
if not hwnd:raise SystemExit('taskbar unavailable')
pending=deque([uia.ControlFromHandle(hwnd)]);count=0;matches=[]
while pending and count<600:
 node=pending.popleft();count+=1
 if 'fixture' in node.Name.lower():matches.append(node.Name)
 child=node.GetFirstChildControl()
 while child and len(pending)+count<600:
  pending.append(child);child=child.GetNextSiblingControl()
print(json.dumps({'scanned_nodes':count,'matched_taskbar_items':len(matches),'matches':matches},ensure_ascii=True))
raise SystemExit(0 if matches else 2)
