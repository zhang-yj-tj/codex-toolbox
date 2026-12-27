// Original Windows CoWork helper. Pure C# entry avoids PowerShell DLR UIA proxy frames.
using System;
using System.IO;
using System.Text;
using System.Drawing;
using System.Drawing.Imaging;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Automation;

public static partial class CoWorkNative {
 [DllImport("kernel32.dll")] static extern uint GetCurrentThreadId();
 delegate bool EnumProc(IntPtr window,IntPtr arg);
 [StructLayout(LayoutKind.Sequential)] struct RECT {public int L,T,R,B;}
 [StructLayout(LayoutKind.Sequential)] struct POINT {public int X,Y;}
 [StructLayout(LayoutKind.Sequential)] struct LASTINPUTINFO {public uint Size,Time;}
 [StructLayout(LayoutKind.Sequential,CharSet=CharSet.Unicode)] struct STARTUPINFO {
  public int cb;public string reserved,desktop,title;public int x,y,width,height,cx,cy,fill,flags;public short show,reserved2;public IntPtr pReserved,stdin,stdout,stderr;
 }
 [StructLayout(LayoutKind.Sequential)] struct PROCESSINFO {public IntPtr process,thread;public uint pid,tid;}
 [StructLayout(LayoutKind.Sequential)] struct FILETIME {public uint low,high;}
 [DllImport("user32.dll")] static extern bool EnumDesktopWindows(IntPtr desktop,EnumProc callback,IntPtr arg);
 [DllImport("user32.dll")] static extern bool EnumChildWindows(IntPtr root,EnumProc callback,IntPtr arg);
 [DllImport("user32.dll")] static extern bool IsWindow(IntPtr window);
 [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr window);
 [DllImport("user32.dll")] static extern bool IsWindowEnabled(IntPtr window);
 [DllImport("user32.dll")] static extern bool IsIconic(IntPtr window);
 [DllImport("user32.dll")] static extern bool IsChild(IntPtr parent,IntPtr child);
 [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr window,out uint pid);
 [DllImport("user32.dll")] static extern IntPtr GetAncestor(IntPtr window,uint flag);
 [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
 [DllImport("user32.dll")] static extern bool GetCursorPos(out POINT point);
 [DllImport("user32.dll")] static extern bool GetLastInputInfo(ref LASTINPUTINFO info);
 [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern int GetWindowText(IntPtr window,StringBuilder value,int count);
 [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern int GetClassName(IntPtr window,StringBuilder value,int count);
 [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr window,out RECT rect);
 [DllImport("user32.dll",EntryPoint="GetWindowLongW")] static extern int GetWindowLong(IntPtr window,int index);
 [DllImport("user32.dll")] static extern int GetDlgCtrlID(IntPtr window);
 [DllImport("user32.dll",CharSet=CharSet.Unicode,SetLastError=true)] static extern IntPtr OpenDesktop(string name,uint flags,bool inherit,uint access);
 [DllImport("user32.dll")] static extern IntPtr OpenInputDesktop(uint flags,bool inherit,uint access);
 [DllImport("user32.dll")] static extern bool SetThreadDesktop(IntPtr desktop);
 [DllImport("user32.dll")] static extern IntPtr GetThreadDesktop(uint thread);
 [DllImport("user32.dll")] static extern bool CloseDesktop(IntPtr desktop);
 [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern bool GetUserObjectInformation(IntPtr obj,int index,StringBuilder value,uint size,out uint needed);
 [DllImport("user32.dll")] static extern bool PrintWindow(IntPtr window,IntPtr dc,uint flags);
 [DllImport("user32.dll",EntryPoint="SendMessageTimeoutW",SetLastError=true)] static extern IntPtr SendMessageTimeout(IntPtr window,uint msg,IntPtr w,IntPtr l,uint flags,uint timeout,out UIntPtr result);
 [DllImport("user32.dll")] static extern IntPtr GetParent(IntPtr window);
 [DllImport("user32.dll",CharSet=CharSet.Unicode,SetLastError=true)] static extern IntPtr SendMessageTimeout(IntPtr window,uint msg,IntPtr w,string l,uint flags,uint timeout,out UIntPtr result);
 [DllImport("user32.dll",SetLastError=true)] static extern bool PostMessage(IntPtr window,uint msg,IntPtr w,IntPtr l);
 [DllImport("kernel32.dll")] static extern IntPtr OpenProcess(uint access,bool inherit,uint pid);
 [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr handle);
 [DllImport("kernel32.dll")] static extern bool GetProcessTimes(IntPtr process,out FILETIME create,out FILETIME exit,out FILETIME kernel,out FILETIME user);
 [DllImport("kernel32.dll",CharSet=CharSet.Unicode)] static extern bool QueryFullProcessImageName(IntPtr process,uint flags,StringBuilder value,ref int size);
 [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)] static extern bool CreateProcess(string app,StringBuilder command,IntPtr pa,IntPtr ta,bool inherit,uint flags,IntPtr env,string cwd,ref STARTUPINFO startup,out PROCESSINFO info);
 [DllImport("user32.dll")] static extern bool SetWindowPos(IntPtr window,IntPtr after,int x,int y,int width,int height,uint flags);
 [DllImport("user32.dll")] static extern bool ShowWindowAsync(IntPtr window,int command);
 [DllImport("user32.dll")] static extern IntPtr GetWindow(IntPtr window,uint command);
 static JavaScriptSerializer serializer=new JavaScriptSerializer {MaxJsonLength=2*1024*1024,RecursionLimit=40};
 static Dictionary<string,object> D(params object[] args){var d=new Dictionary<string,object>();for(int i=0;i<args.Length;i+=2)d[(string)args[i]]=args[i+1];return d;}
 static string S(Dictionary<string,object> d,string key,string fallback=""){return d.ContainsKey(key)&&d[key]!=null?Convert.ToString(d[key]):fallback;}
 static int I(Dictionary<string,object> d,string key,int fallback){return d.ContainsKey(key)?Convert.ToInt32(d[key]):fallback;}
 static string Trim(string value){return value==null?"":value.Substring(0,Math.Min(value.Length,1200));}
 static string Hash(string value){using(var hash=SHA256.Create())return BitConverter.ToString(hash.ComputeHash(Encoding.UTF8.GetBytes(value))).Replace("-","").ToLowerInvariant();}
 static string Name(IntPtr window,bool cls=false){var text=new StringBuilder(1024);if(cls)GetClassName(window,text,text.Capacity);else GetWindowText(window,text,text.Capacity);return text.ToString();}
 static string DesktopName(IntPtr desk){uint size;var text=new StringBuilder(512);return desk!=IntPtr.Zero&&GetUserObjectInformation(desk,2,text,1024,out size)?text.ToString():"unavailable";}
 static string InputDesktop(){var desk=OpenInputDesktop(0,false,1);try{return DesktopName(desk);}finally{if(desk!=IntPtr.Zero)CloseDesktop(desk);}}
 static uint InputTime(){var i=new LASTINPUTINFO();i.Size=(uint)Marshal.SizeOf(i);GetLastInputInfo(ref i);return i.Time;}
 static Dictionary<string,object> ObserveInput(){
  Dictionary<string,object> result=null;var thread=new Thread(delegate(){var desk=OpenInputDesktop(0,false,0x41);try{
   if(desk==IntPtr.Zero||!SetThreadDesktop(desk)){result=D("available",false);return;}
   POINT point;bool cursor=GetCursorPos(out point);result=D("available",true,"desktop",DesktopName(desk),"foreground",GetForegroundWindow().ToInt64(),"x",point.X,"y",point.Y,"cursor_available",cursor,"input",InputTime());
  }finally{if(desk!=IntPtr.Zero)CloseDesktop(desk);}});thread.SetApartmentState(ApartmentState.MTA);thread.Start();thread.Join(3000);return result??D("available",false);
 }
 static long ProcessStart(IntPtr process){FILETIME c,e,k,u;if(!GetProcessTimes(process,out c,out e,out k,out u))return 0;return ((long)c.high<<32)|c.low;}
 static string GroupIdentity(IntPtr window){
  var root=GetAncestor(window,3);uint pid;GetWindowThreadProcessId(root,out pid);var process=OpenProcess(0x1000,false,pid);long start=0;
  if(process!=IntPtr.Zero)try{start=ProcessStart(process);}finally{CloseHandle(process);}return Hash(root.ToInt64()+"|"+pid+"|"+start);
 }
 static Dictionary<string,object> Info(IntPtr window){
  uint pid;uint tid=GetWindowThreadProcessId(window,out pid);var process=OpenProcess(0x1000,false,pid);long started=0;string exe="";
  if(process!=IntPtr.Zero){try{started=ProcessStart(process);var name=new StringBuilder(32768);int n=name.Capacity;if(QueryFullProcessImageName(process,0,name,ref n))exe=name.ToString();}finally{CloseHandle(process);}}
  var cls=Name(window,true);RECT rect;GetWindowRect(window,out rect);string desk=DesktopName(GetThreadDesktop(tid));if(desk=="unavailable")desk=DesktopName(GetThreadDesktop(GetCurrentThreadId()));
  return D("access",WindowAccess(pid,started),"taskbar_eligible",IsWindowVisible(window)&&(GetWindowLong(window,-20)&0x80)==0&&(GetWindow(window,4)==IntPtr.Zero||(GetWindowLong(window,-20)&0x40000)!=0),"topmost",(GetWindowLong(window,-20)&8)!=0,"group_identity",GroupIdentity(window),"hwnd",window.ToInt64(),"pid",pid,"process_start",started,"class",cls,"title",Name(window),"executable",exe,"desktop",desk,"identity",Hash(window.ToInt64()+"|"+pid+"|"+started+"|"+cls),"minimized",IsIconic(window),"enabled",IsWindowEnabled(window),"rect",D("x",rect.L,"y",rect.T,"width",rect.R-rect.L,"height",rect.B-rect.T));
 }
 static IntPtr Target(Dictionary<string,object> args){
  var expected=(Dictionary<string,object>)args["target"];var window=new IntPtr(Convert.ToInt64(expected["hwnd"]));if(!IsWindow(window))throw new InvalidOperationException("STALE_WINDOW");
  bool belongs=false;EnumDesktopWindows(GetThreadDesktop(GetCurrentThreadId()),delegate(IntPtr candidate,IntPtr unused){if(candidate==window)belongs=true;return !belongs;},IntPtr.Zero);if(!belongs)throw new InvalidOperationException("WINDOW_CHANGED");
  var current=Info(window);if(Convert.ToInt64(current["process_start"])==0)throw new InvalidOperationException("WINDOW_IDENTITY_UNAVAILABLE");
  if(S(current,"identity")!=S(expected,"identity")||S(current,"group_identity")!=S(expected,"group_identity")||S(current,"title")!=S(expected,"title")||S(current,"desktop")!=S(args,"desktop"))throw new InvalidOperationException("WINDOW_CHANGED: list and claim again");
  return window;
 }
 static void WriteGuard(IntPtr target,string mode){
  if(DesktopName(GetThreadDesktop(GetCurrentThreadId()))!=InputDesktop()){
   if(mode=="shared")throw new NativeFailure("INPUT_DESKTOP_UNAVAILABLE");
   return;
  }
  var foreground=GetForegroundWindow();if(mode=="shared"&&(foreground==IntPtr.Zero||!IsWindow(foreground)||GetAncestor(foreground,3)==IntPtr.Zero))throw new NativeFailure("INPUT_FOREGROUND_UNAVAILABLE");
  if(foreground!=IntPtr.Zero&&GetAncestor(foreground,3)==GetAncestor(target,3))throw new InvalidOperationException("USER_ACTIVE_WINDOW: use a different window or a private session");
 }
 static bool NativeEdit(string cls){return cls.Equals("Edit",StringComparison.OrdinalIgnoreCase)||cls.StartsWith("RichEdit",StringComparison.OrdinalIgnoreCase)||cls.StartsWith("WindowsForms10.EDIT",StringComparison.OrdinalIgnoreCase);}
 static bool NativeButton(string cls){return cls.Equals("Button",StringComparison.OrdinalIgnoreCase)||cls.StartsWith("WindowsForms10.BUTTON",StringComparison.OrdinalIgnoreCase);}
 static bool Password(IntPtr window,string cls){return NativeEdit(cls)&&(GetWindowLong(window,-16)&0x20)!=0;}
 static string Text(IntPtr window){UIntPtr result;var memory=Marshal.AllocHGlobal(2402);try{Marshal.WriteInt16(memory,0);if(SendMessageTimeout(window,0x000D,new IntPtr(1200),memory,2,1000,out result)==IntPtr.Zero)return "";return Marshal.PtrToStringUni(memory)??"";}finally{Marshal.FreeHGlobal(memory);}}
 // BM_GETCHECK returns zero for a legitimately unchecked box. Only a successful
 // SendMessageTimeout call makes that result trustworthy.
 static Dictionary<string,object> CheckStateResult(bool delivered,ulong state,int error){
  if(!delivered)return D("checked_state",null,"checked",null,"checked_state_error",MessageFailure(error,0x00F0,false).Message,"checked_state_win32_error",error);
  if(state==0)return D("checked_state","unchecked","checked",false);
  if(state==1)return D("checked_state","checked","checked",true);
  if(state==2)return D("checked_state","indeterminate","checked",null);
  return D("checked_state",null,"checked",null,"checked_state_error","CHECK_STATE_UNRECOGNIZED");
 }
 static Dictionary<string,object> ReadCheckbox(IntPtr window,uint timeout){
  UIntPtr result;SetLastError(0);
  bool delivered=SendMessageTimeout(window,0x00F0,IntPtr.Zero,IntPtr.Zero,2,timeout,out result)!=IntPtr.Zero;
  int error=Marshal.GetLastWin32Error();
  return CheckStateResult(delivered,result.ToUInt64(),error);
 }
 static Dictionary<string,object> NativeNode(IntPtr window){return DescribeNativeNode(window,IntPtr.Zero,0);}
 static Dictionary<string,object> DescribeNativeNode(IntPtr window,IntPtr scopedTarget,uint scopedPid){
  bool scoped=scopedTarget!=IntPtr.Zero;
  if(scoped)RequireScopedButton(scopedTarget,scopedPid,window);
  string cls=Name(window,true);if(scoped&&!NativeButton(cls))throw new NativeFailure("STALE_ELEMENT");
  bool password=!scoped&&Password(window,cls);var patterns=new List<string>();int style=GetWindowLong(window,-16);
  if(NativeEdit(cls)&&(style&0x800)==0)patterns.Add("set_value");
  int kind=style&15;bool checkbox=NativeButton(cls)&&(kind==2||kind==3||kind==5||kind==6);
  if(NativeButton(cls)&&(kind==0||kind==1||kind==11))patterns.Add("invoke");
  if(checkbox)patterns.Add("toggle");
  var node=D("native_parent",GetParent(window).ToInt64(),"native_parent_class",Name(GetParent(window),true),"name",password?"[PROTECTED]":Trim(Name(window)),"class",cls,"automation_id",GetDlgCtrlID(window).ToString(),"control_type",NativeEdit(cls)?"Edit":NativeButton(cls)?"Button":"NativeWindow","is_password",password,"enabled",IsWindowEnabled(window),"value",password?"[PROTECTED]":NativeEdit(cls)?Trim(Text(window)):null,"patterns",patterns,"backend","win32","locator",D("kind","native","hwnd",window.ToInt64(),"class",cls,"id",GetDlgCtrlID(window),"name",password?"":Name(window)));
  if(checkbox){
   uint timeout=500;
   if(scoped){RequireScopedButton(scopedTarget,scopedPid,window);timeout=(uint)Math.Min(500,Remaining(elevatedDeadline));}
   foreach(var field in ReadCheckbox(window,timeout))node[field.Key]=field.Value;
  }
  if(scoped)RequireScopedButton(scopedTarget,scopedPid,window);
  return node;
 }
 static Dictionary<string,object> Snapshot(Dictionary<string,object> args,IntPtr target){
  var nodes=new List<Dictionary<string,object>>();int maximum=Math.Max(1,Math.Min(300,I(args,"max_nodes",150)));string backend=S(args,"backend","auto");bool uiaFailed=false;
  if(backend!="uia"){
   EnumChildWindows(target,delegate(IntPtr child,IntPtr unused){if(nodes.Count>=maximum)return false;string cls=Name(child,true);if(NativeEdit(cls)||NativeButton(cls)){bool seen=false;foreach(var node in nodes){var locator=(Dictionary<string,object>)node["locator"];if(S(locator,"kind")=="native"&&Convert.ToInt64(locator["hwnd"])==child.ToInt64())seen=true;}if(!seen)nodes.Add(NativeNode(child));}return true;},IntPtr.Zero);
  }
  return D("nodes",nodes,"uia_unavailable",uiaFailed,"max_nodes",maximum,"truncated",nodes.Count>=maximum,"window",Info(target));
 }
 // The elevated snapshot is intentionally limited to native buttons within the
 // exact leased process and its same-process child/owner hierarchy.
 static void ReadDesktopGuard(){
  ElevationDispatchGuard();
  string current=DesktopName(GetThreadDesktop(GetCurrentThreadId())),input=InputDesktop();
  if(current=="unavailable"||input=="unavailable"||current!=input)throw new NativeFailure("INPUT_DESKTOP_UNAVAILABLE");
 }
 static Dictionary<string,object> CheckReadTarget(Dictionary<string,object> args,IntPtr target){
  ReadDesktopGuard();
  var expected=(Dictionary<string,object>)args["target"];uint pid=WindowPid(target);
  if(pid==0||pid!=Convert.ToUInt32(expected["pid"])||WindowPid(GetAncestor(target,3))!=pid)
   throw new NativeFailure("WINDOW_CHANGED");
  var access=WindowAccess(pid,Convert.ToInt64(expected["process_start"]));string status=S(access,"status");
  if(status!="available"&&status!="ELEVATION_REQUIRED")throw new NativeFailure(status,false,D("access",access));
  return access;
 }
 static bool ScopedButton(IntPtr target,uint pid,IntPtr child){
  if(WindowPid(target)!=pid||WindowPid(GetAncestor(target,3))!=pid)return false;
  var parent=GetParent(child);
  return IsChild(target,child)&&WindowPid(child)==pid&&parent!=IntPtr.Zero&&WindowPid(parent)==pid&&
   (parent==target||IsChild(target,parent))&&WindowPid(GetAncestor(child,3))==pid&&NativeButton(Name(child,true));
 }
 static void RequireScopedButton(IntPtr target,uint pid,IntPtr child){
  ReadDesktopGuard();
  if(!ScopedButton(target,pid,child))throw new NativeFailure("STALE_ELEMENT");
 }
 static Dictionary<string,object> ElevatedSnapshot(Dictionary<string,object> args,IntPtr target){
  var access=CheckReadTarget(args,target);
  if(S(access,"status")!="available"||Convert.ToInt32(access["target_integrity_rid"])!=0x3000)
   throw new NativeFailure("ELEVATION_TARGET_CHANGED");
  uint pid=WindowPid(target);var expected=(Dictionary<string,object>)args["target"];
  IntPtr process=OpenProcess(0x101000,false,pid);
  if(process==IntPtr.Zero)throw new NativeFailure("WINDOW_IDENTITY_UNAVAILABLE");
  try{
   if(ProcessStart(process)!=Convert.ToInt64(expected["process_start"])||WaitForSingleObject(process,0)!=258)
    throw new NativeFailure("WINDOW_CHANGED");
   var nodes=new List<Dictionary<string,object>>();var seen=new HashSet<long>();int maximum=Math.Max(1,Math.Min(300,I(args,"max_nodes",150)));
   Exception failure=null;
   EnumChildWindows(target,delegate(IntPtr child,IntPtr unused){
    try{
     ReadDesktopGuard();
     if(WaitForSingleObject(process,0)!=258)throw new NativeFailure("WINDOW_CHANGED");
     if(nodes.Count>=maximum)return false;
     if(ScopedButton(target,pid,child)&&seen.Add(child.ToInt64()))nodes.Add(DescribeNativeNode(child,target,pid));
     return true;
    }catch(Exception error){failure=error;return false;}
   },IntPtr.Zero);
   if(failure!=null)throw failure;
   ReadDesktopGuard();
   if(WaitForSingleObject(process,0)!=258||Target(args)!=target)throw new NativeFailure("WINDOW_CHANGED");
   access=CheckReadTarget(args,target);
   if(S(access,"status")!="available"||Convert.ToInt32(access["target_integrity_rid"])!=0x3000)
    throw new NativeFailure("ELEVATION_TARGET_CHANGED");
   var window=Info(target);ElevationDispatchGuard();
   return D("nodes",nodes,"uia_unavailable",false,"max_nodes",maximum,"truncated",nodes.Count>=maximum,
    "window",window,"inspection_scope","same_process_native_buttons_only");
  }finally{CloseHandle(process);}
 }
 static NativeFailure MessageFailure(int error,uint message,bool mutating,bool partial=false){
  string code=error==5?"WIN32_ACCESS_DENIED":error==1460?"WIN32_MESSAGE_TIMEOUT":"WIN32_MESSAGE_FAILED";
  return new NativeFailure(code,partial||(mutating&&error!=5),D("win32_error",error,"message_id",message,"partial_mutation",partial));
 }
 static UIntPtr Message(IntPtr window,uint message,IntPtr value,bool mutating,bool partial=false){
  UIntPtr result;SetLastError(0);
  if(SendMessageTimeout(window,message,value,IntPtr.Zero,2,2000,out result)==IntPtr.Zero)
   throw MessageFailure(Marshal.GetLastWin32Error(),message,mutating,partial);
  return result;
 }
 static uint WindowPid(IntPtr window){uint pid;GetWindowThreadProcessId(window,out pid);return pid;}
 static IntPtr ValidateControl(Dictionary<string,object> args,IntPtr target,bool strict){
  var node=(Dictionary<string,object>)args["node"];var locator=(Dictionary<string,object>)node["locator"];
  if(S(locator,"kind")!="native")throw new NativeFailure("BACKGROUND_PATTERN_UNSUPPORTED");
  var child=new IntPtr(Convert.ToInt64(locator["hwnd"]));var parent=GetParent(child);string cls=Name(child,true);
  uint pid=WindowPid(target);
  if(!IsChild(target,child)||cls!=S(locator,"class")||GetDlgCtrlID(child)!=I(locator,"id",0)||
    WindowPid(child)!=pid||parent==IntPtr.Zero||WindowPid(parent)!=pid||
    (strict&&(WindowPid(GetAncestor(target,3))!=pid||!node.ContainsKey("native_parent")||
      Convert.ToInt64(node["native_parent"])!=parent.ToInt64()||S(node,"native_parent_class")!=Name(parent,true)))||
    (NativeButton(cls)&&Name(child)!=S(locator,"name")))
   throw new NativeFailure("STALE_ELEMENT");
  if(!IsWindowEnabled(target)||!IsWindowEnabled(child))throw new NativeFailure("ELEMENT_DISABLED");
  if(strict&&(!IsWindowVisible(target)||!IsWindowVisible(child)))throw new NativeFailure("ELEMENT_HIDDEN");
  int style=GetWindowLong(child,-16),kind=style&15;string action=S(args,"action");
  if(action=="set_value"&&NativeEdit(cls)&&(style&0x800)==0){if(S(args,"text").Length>65536)throw new NativeFailure("TEXT_TOO_LONG");}
  else if(action=="invoke"&&NativeButton(cls)&&(kind==0||kind==1||kind==11)){}
  else if(action=="toggle"&&NativeButton(cls)&&(kind==2||kind==3||kind==5||kind==6)){}
  else throw new NativeFailure("BACKGROUND_PATTERN_UNSUPPORTED");
  return child;
 }
 static void BeforeWrite(Dictionary<string,object> args,IntPtr target){
  ElevationDispatchGuard();
  if(S(args,"request_elevation").Equals("true",StringComparison.OrdinalIgnoreCase))Remaining(Convert.ToInt64(args["dispatch_deadline"]));
  WriteGuard(target,S(args,"mode"));
  if(Target(args)!=target)throw new NativeFailure("WINDOW_CHANGED");
  var access=CheckMutationTarget(args,target);
  if(S(access,"status")!="available")throw new NativeFailure(S(access,"status"),false,D("access",access));
 }
 static Dictionary<string,object> Action(Dictionary<string,object> args,IntPtr target){
  BeforeWrite(args,target);
  string action=S(args,"action");bool strict=elevatedServer!=IntPtr.Zero;
  var child=ValidateControl(args,target,strict);string cls=Name(child,true);
  bool password=Password(child,cls), valueMatches=false;
  string text=S(args,"text");
  if(action=="set_value"){
   ElevationDispatchGuard();WriteGuard(target,S(args,"mode"));
   UIntPtr result;SetLastError(0);
   if(SendMessageTimeout(child,0x000C,IntPtr.Zero,text,2,2000,out result)==IntPtr.Zero)
    throw MessageFailure(Marshal.GetLastWin32Error(),0x000C,true);
   valueMatches=!password&&Text(child)==text;
  }else{
   bool partial=false;
   if(action=="toggle"){
    int current=(int)Message(child,0x00F0,IntPtr.Zero,false).ToUInt64();
    BeforeWrite(args,target);if(ValidateControl(args,target,strict)!=child)throw new NativeFailure("STALE_ELEMENT");
    ElevationDispatchGuard();WriteGuard(target,S(args,"mode"));
    Message(child,0x00F1,new IntPtr(current==0?1:0),true);
    partial=true;
   }
   try{
    // Send the standard parent's semantic notification directly; never enter BM_CLICK's physical click path.
    BeforeWrite(args,target);if(ValidateControl(args,target,strict)!=child)throw new NativeFailure("STALE_ELEMENT");
    UIntPtr sent;var parent=GetParent(child);var id=new IntPtr(GetDlgCtrlID(child));
    ElevationDispatchGuard();WriteGuard(target,S(args,"mode"));SetLastError(0);
    if(SendMessageTimeout(parent,0x0111,id,child,2,2000,out sent)==IntPtr.Zero)
     throw MessageFailure(Marshal.GetLastWin32Error(),0x0111,true,partial);
   }catch(NativeFailure error){
    if(partial)throw new NativeFailure(error.Message,true,error.Details);
    throw;
   }catch(Exception){if(partial)throw new NativeFailure("PARTIAL_TOGGLE_UNKNOWN",true);throw;}
  }
  return D("provider_returned",true,"value_matches",valueMatches,"protected_readback",password,"application_result_requires_readback",action!="set_value"||password);
 }
 // A colored frame around an otherwise empty client area must not make an
 // unavailable Chromium capture look rendered. A uniform center is only a
 // conservative diagnostic: a genuinely flat window can also be uniform.
 public static Dictionary<string,object> AnalyzeCapture(Bitmap image,bool printed){
  int width=image.Width,height=image.Height;var all=new HashSet<int>();var center=new HashSet<int>();
  int xstep=Math.Max(1,width/80),ystep=Math.Max(1,height/80);
  for(int y=0;y<height;y+=ystep)for(int x=0;x<width;x+=xstep){
   int color=image.GetPixel(x,y).ToArgb();all.Add(color);
   if(x>=width/10&&x<width-width/10&&y>=height/10&&y<height-height/10)center.Add(color);
  }
  return D("sampled_colors",all.Count,"center_sampled_colors",center.Count,
           "capture_quality",printed&&all.Count>1&&center.Count>1?"rendered_verify_visually":"uniform_or_unavailable_do_not_claim_visual_verification");
 }
 static Dictionary<string,object> Capture(Dictionary<string,object> args,IntPtr target){
  if(IsIconic(target))throw new InvalidOperationException("CAPTURE_MINIMIZED_UNSUPPORTED: no restore was attempted");RECT rect;if(!GetWindowRect(target,out rect))throw new InvalidOperationException("CAPTURE_UNAVAILABLE");int width=rect.R-rect.L,height=rect.B-rect.T;
  if(width<=0||height<=0||(long)width*height>16000000)throw new InvalidOperationException("CAPTURE_SIZE_LIMIT");string file=S(args,"output");bool printed;Dictionary<string,object> quality;
  using(var image=new Bitmap(width,height))using(var graphics=Graphics.FromImage(image)){
   graphics.Clear(Color.Magenta);var dc=graphics.GetHdc();try{printed=PrintWindow(target,dc,0);}finally{graphics.ReleaseHdc(dc);}
   quality=AnalyzeCapture(image,printed);
   using(var stream=new FileStream(file,FileMode.CreateNew,FileAccess.Write,FileShare.None))image.Save(stream,ImageFormat.Png);
  }
  quality["path"]=file;quality["width"]=width;quality["height"]=height;quality["printwindow_returned"]=printed;return quality;
 }
 static Dictionary<string,object> Launch(Dictionary<string,object> args){
  var startup=new STARTUPINFO();startup.cb=Marshal.SizeOf(startup);startup.desktop="WinSta0\\"+S(args,"desktop");startup.flags=1;startup.show=4;
  PROCESSINFO p;if(!CreateProcess(S(args,"executable"),new StringBuilder(S(args,"command_line")),IntPtr.Zero,IntPtr.Zero,false,0x08000000,IntPtr.Zero,S(args,"working_directory"),ref startup,out p))throw new InvalidOperationException("APP_START_FAILED_WIN32_"+Marshal.GetLastWin32Error());
  long start=ProcessStart(p.process);CloseHandle(p.thread);CloseHandle(p.process);
  var windows=new List<Dictionary<string,object>>();var deadline=DateTime.UtcNow.AddSeconds(3);
  do { EnumDesktopWindows(GetThreadDesktop(GetCurrentThreadId()),delegate(IntPtr window,IntPtr unused){uint pid;GetWindowThreadProcessId(window,out pid);if(pid==p.pid&&IsWindowVisible(window)&&Name(window).Length>0){
    // Only our newly started process. No permanent NOACTIVATE or TOOLWINDOW styles.
    bool lowered=SetWindowPos(window,new IntPtr(1),0,0,0,0,0x213);var info=Info(window);info["lowered_without_activation"]=lowered;windows.Add(info);}return true;},IntPtr.Zero);
    if(windows.Count==0)System.Threading.Thread.Sleep(80);
  }while(windows.Count==0&&DateTime.UtcNow<deadline);
  return D("pid",p.pid,"process_start",start,"started",true,"windows",windows,"window_not_yet_verified",windows.Count==0,"startup_no_activate_requested",true,"taskbar_notice","Normal eligible windows remain on the current taskbar in shared mode; private desktops do not. Applications can ignore startup flags or create windows later.");
 }
 static bool BehindApplications(IntPtr target){
  // Shell wallpaper and hidden worker windows can follow HWND_BOTTOM.
  bool found=false,behind=true;
  EnumDesktopWindows(GetThreadDesktop(GetCurrentThreadId()),delegate(IntPtr other,IntPtr unused){
   if(other==target)found=true;
   else if(found&&IsWindowVisible(other)&&!IsIconic(other)&&GetAncestor(other,3)!=target){
    string cls=Name(other,true);
    if(cls!="Progman"&&cls!="WorkerW"&&cls!="Shell_TrayWnd"&&cls!="Shell_SecondaryTrayWnd"){
     behind=false;
     return false;
    }
   }
   return true;
  },IntPtr.Zero);
  return found&&behind;
 }
 static Dictionary<string,object> WindowState(Dictionary<string,object> args,IntPtr target){
  string action=S(args,"action");
  if(action!="minimize"&&action!="restore_background"&&action!="send_to_back")
   throw new NativeFailure("INVALID_WINDOW_STATE");
  BeforeWrite(args,target);
  if(!IsWindowVisible(target)||!IsWindowEnabled(target)||GetWindow(target,4)!=IntPtr.Zero||GetAncestor(target,3)!=target)
   throw new NativeFailure("WINDOW_STATE_REQUIRES_ENABLED_ROOT");
  if((GetWindowLong(target,-20)&8)!=0)throw new NativeFailure("WINDOW_TOPMOST_UNSUPPORTED");
  bool wasMinimized=IsIconic(target);
  bool minimize=action=="minimize";
  if(action=="restore_background"&&!wasMinimized)throw new NativeFailure("WINDOW_NOT_MINIMIZED");
  bool dispatched=false;
  try{
   if(minimize!=wasMinimized&&action!="send_to_back"){
    WriteGuard(target,S(args,"mode"));
    // SW_SHOWMINNOACTIVE (7) / SW_SHOWNOACTIVATE (4). Never use SW_RESTORE or focus restoration.
    if(!ShowWindowAsync(target,minimize?7:4))throw new NativeFailure("WINDOW_SHOW_NOT_QUEUED");
    dispatched=true;
    var timer=System.Diagnostics.Stopwatch.StartNew();
    while(IsIconic(target)!=minimize&&timer.ElapsedMilliseconds<2000)Thread.Sleep(25);
    if(IsIconic(target)!=minimize)throw new NativeFailure("WINDOW_STATE_UNVERIFIED",true);
   }
   if(!minimize){
    BeforeWrite(args,target);
    // HWND_BOTTOM, NOSIZE | NOMOVE | NOACTIVATE | NOOWNERZORDER | ASYNCWINDOWPOS.
    WriteGuard(target,S(args,"mode"));
    if(!SetWindowPos(target,new IntPtr(1),0,0,0,0,0x4213))throw new NativeFailure("WINDOW_LOWER_FAILED");
    dispatched=true;
    var timer=System.Diagnostics.Stopwatch.StartNew();
    while(!BehindApplications(target)&&timer.ElapsedMilliseconds<1200)Thread.Sleep(25);
   }
   if(Target(args)!=target||!IsWindowVisible(target))throw new NativeFailure("WINDOW_CHANGED",dispatched);
   WriteGuard(target,S(args,"mode"));
   bool iconic=IsIconic(target),bottom=BehindApplications(target);
   if(iconic!=(action=="send_to_back"?wasMinimized:minimize)||(!minimize&&!bottom))
    throw new NativeFailure("WINDOW_STATE_UNVERIFIED",dispatched);
   return D("action",action,"was_minimized",wasMinimized,"minimized",iconic,"behind_applications",bottom,"dispatched",dispatched);
  }catch(NativeFailure error){
   if(dispatched)throw new NativeFailure(error.Message,true,error.Details);
   throw;
  }catch(Exception){
   if(dispatched)throw new NativeFailure("WINDOW_STATE_UNVERIFIED",true);
   throw;
  }
 }
 static object Execute(Dictionary<string,object> args,IntPtr desktop){
  string op=S(args,"op");
  if(op=="list"){
   var windows=new List<Dictionary<string,object>>();EnumDesktopWindows(desktop,delegate(IntPtr window,IntPtr unused){if(windows.Count>=256)return false;if(IsWindowVisible(window)&&Name(window).Length>0){string cls=Name(window,true);if(cls!="Progman"&&cls!="Shell_TrayWnd"&&cls!="Shell_SecondaryTrayWnd")windows.Add(Info(window));}return true;},IntPtr.Zero);
   return D("windows",windows,"desktop",S(args,"desktop"));
  }
  if(op=="processes"){
   var running=new List<int>();foreach(var process in System.Diagnostics.Process.GetProcessesByName(Path.GetFileNameWithoutExtension(S(args,"executable")))){try{running.Add(process.Id);}finally{process.Dispose();}}
   return D("running_count",running.Count);
  }
  if(op=="launch")return Launch(args);
  var target=Target(args);
  if(op=="window_state")return WindowState(args,target);
  if(op=="validate"){if(S(args,"write")=="yes")BeforeWrite(args,target);return Info(target);}
  if(op=="snapshot")return elevatedServer!=IntPtr.Zero?ElevatedSnapshot(args,target):Snapshot(args,target);
  if(op=="capture")return Capture(args,target);
  if(op=="action")return Action(args,target);
  if(op=="close"){
   BeforeWrite(args,target);
   if(elevatedServer!=IntPtr.Zero&&WindowPid(GetAncestor(target,3))!=WindowPid(target))throw new NativeFailure("WINDOW_CHANGED");
   ElevationDispatchGuard();WriteGuard(target,S(args,"mode"));SetLastError(0);if(!PostMessage(target,0x10,IntPtr.Zero,IntPtr.Zero)){
    int error=Marshal.GetLastWin32Error();throw new NativeFailure(error==5?"WIN32_ACCESS_DENIED":"CLOSE_NOT_POSTED",false,D("win32_error",error,"message_id",0x10));
   }
   return D("close_requested",true,"closed",false,"application_result_requires_readback",true);
  }
  throw new InvalidOperationException("UNKNOWN_BACKEND_OPERATION");
 }
 static Dictionary<string,object> RunRequest(Dictionary<string,object> args,bool elevated){
  Dictionary<string,object> answer;IntPtr desktop=IntPtr.Zero;
  var before=ObserveInput();bool mutation=false;
  try{
   string name=S(args,"desktop");
   if(name.Length==0||name.Length>64||name.IndexOfAny(new char[]{'\\','/','\0'})>=0||name.Equals("Winlogon",StringComparison.OrdinalIgnoreCase))throw new InvalidOperationException("DESKTOP_NOT_ALLOWED");
   if(S(args,"mode")=="private"&&!System.Text.RegularExpressions.Regex.IsMatch(name,"^cw_[a-f0-9]{32}$"))throw new InvalidOperationException("PRIVATE_DESKTOP_NOT_OWNED");
   desktop=OpenDesktop(name,0,false,0xC3);if(desktop==IntPtr.Zero||!SetThreadDesktop(desktop))throw new InvalidOperationException("DESKTOP_UNAVAILABLE");
   mutation=S(args,"op")=="action"||S(args,"op")=="close"||S(args,"op")=="launch"||S(args,"op")=="window_state";
   if(S(args,"op")=="action"||S(args,"op")=="close"){
    if(elevated||S(args,"request_elevation").Equals("true",StringComparison.OrdinalIgnoreCase))Remaining(Convert.ToInt64(args["dispatch_deadline"]));
    var target=Target(args);var access=CheckMutationTarget(args,target);
    if(elevated&&Convert.ToInt32(access["target_integrity_rid"])!=0x3000)throw new NativeFailure("ELEVATION_TARGET_CHANGED");
    if(S(access,"status")=="ELEVATION_REQUIRED"){
     if(!elevated&&S(args,"request_elevation").Equals("true",StringComparison.OrdinalIgnoreCase)){
      try{return Elevate(args,access,target);}finally{if(desktop!=IntPtr.Zero){CloseDesktop(desktop);desktop=IntPtr.Zero;}}
     }
     throw new NativeFailure("ELEVATION_REQUIRED",false,D("access",access));
    }
   }
   if(S(args,"op")=="snapshot"&&(elevated||S(args,"request_elevation").Equals("true",StringComparison.OrdinalIgnoreCase))){
    if(!NativeElevatable(args))throw new NativeFailure("ELEVATION_NATIVE_SHARED_ONLY");
    Remaining(Convert.ToInt64(args["dispatch_deadline"]));
    var target=Target(args);var access=CheckReadTarget(args,target);
    if(elevated&&Convert.ToInt32(access["target_integrity_rid"])!=0x3000)throw new NativeFailure("ELEVATION_TARGET_CHANGED");
    if(S(access,"status")=="ELEVATION_REQUIRED"){
     if(!elevated){
      try{return Elevate(args,access,target);}finally{if(desktop!=IntPtr.Zero){CloseDesktop(desktop);desktop=IntPtr.Zero;}}
     }
     throw new NativeFailure("ELEVATION_REQUIRED",false,D("access",access));
    }
   }
   answer=D("ok",true,"data",Execute(args,desktop));
  }catch(Exception error){
   string code=error is InvalidOperationException||error is TimeoutException?error.Message.Split(':')[0]:error is ElementNotAvailableException?"STALE_ELEMENT":error is UnauthorizedAccessException?"ACCESS_DENIED":"BACKEND_PROVIDER_ERROR";
   if(code.Length>100||!System.Text.RegularExpressions.Regex.IsMatch(code,"^[A-Z0-9_]+$"))code="BACKEND_PROVIDER_ERROR";bool rejected=code=="USER_ACTIVE_WINDOW"||code=="STALE_WINDOW"||code=="WINDOW_CHANGED"||code=="STALE_ELEMENT"||code=="ELEMENT_DISABLED"||code=="ELEMENT_READONLY"||code=="TEXT_TOO_LONG"||code=="BACKGROUND_PATTERN_UNSUPPORTED"||code=="PRIVATE_DESKTOP_NOT_OWNED"||code=="DESKTOP_NOT_ALLOWED"||code=="DESKTOP_UNAVAILABLE"||code=="WINDOW_IDENTITY_UNAVAILABLE"||code.StartsWith("APP_START_FAILED_WIN32_");
   var native=error as NativeFailure;
   if(native!=null)answer=D("ok",false,"error",native.Message,"exception_type",error.GetType().Name,"mutation_may_have_run",native.MayHaveRun,"details",native.Details);
   else answer=D("ok",false,"error",code,"exception_type",error.GetType().Name,"mutation_may_have_run",mutation&&!rejected);
  }
  var after=ObserveInput();bool available=Convert.ToBoolean(before["available"])&&Convert.ToBoolean(after["available"]);
  bool userInput=available&&!Equals(before["input"],after["input"]);bool foreground=available&&!Equals(before["foreground"],after["foreground"]);bool cursor=available&&(!Equals(before["x"],after["x"])||!Equals(before["y"],after["y"]));
  answer["desktop_changed"]=available&&!Equals(before["desktop"],after["desktop"]);answer["foreground_changed"]=foreground;answer["cursor_changed"]=cursor;answer["input_activity_observed"]=userInput;answer["possible_interference"]=!available||(!userInput&&(foreground||cursor));
  if(desktop!=IntPtr.Zero)CloseDesktop(desktop);
  return answer;
 }
 [MTAThread] public static void Main(string[] command){
  if(command.Length!=0){ElevatedEntry(command);return;}
  Console.InputEncoding=new UTF8Encoding(false);Console.OutputEncoding=new UTF8Encoding(false);
  bool accepted=false;
  try{
   string input=Console.In.ReadToEnd();
   if(input.Length>1000000)throw new NativeFailure("REQUEST_TOO_LARGE");
   var args=serializer.Deserialize<Dictionary<string,object>>(input);
   accepted=S(args,"op")=="action"||S(args,"op")=="close"||S(args,"op")=="launch";
   Console.WriteLine(serializer.Serialize(RunRequest(args,false)));
  }catch(Exception){Console.WriteLine(serializer.Serialize(D("ok",false,"error","HELPER_REQUEST_INVALID","mutation_may_have_run",accepted)));}
 }
}
