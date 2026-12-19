using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Pipes;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Security.Principal;
using System.Text;
using Microsoft.Win32.SafeHandles;

// A single native window request can cross a normal UAC runas boundary.
// The elevated entry accepts only an authenticated, one-use local pipe.
public static partial class CoWorkNative {
 [DllImport("kernel32.dll")] static extern IntPtr GetCurrentProcess();
 [DllImport("kernel32.dll")] static extern uint GetCurrentProcessId();
 [DllImport("kernel32.dll",SetLastError=true)] static extern IntPtr CreateToolhelp32Snapshot(uint flags,uint pid);
 [StructLayout(LayoutKind.Sequential,CharSet=CharSet.Unicode)] struct PROCESSENTRY32 {
  public uint size,usage,pid;public UIntPtr defaultHeap;public uint module,threads,parent;public int priority;public uint flags;
  [MarshalAs(UnmanagedType.ByValTStr,SizeConst=260)] public string executable;
 }
 [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)] static extern bool Process32First(IntPtr snapshot,ref PROCESSENTRY32 entry);
 [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)] static extern bool Process32Next(IntPtr snapshot,ref PROCESSENTRY32 entry);
 static uint CreatorPid(){
  var snapshot=CreateToolhelp32Snapshot(2,0);
  if(snapshot==new IntPtr(-1))throw new NativeFailure("ELEVATION_BROKER_IDENTITY_UNAVAILABLE");
  try{
   var entry=new PROCESSENTRY32 {size=(uint)Marshal.SizeOf(typeof(PROCESSENTRY32))};
   if(Process32First(snapshot,ref entry))do {
    if(entry.pid==GetCurrentProcessId())return entry.parent;
   }while(Process32Next(snapshot,ref entry));
   throw new NativeFailure("ELEVATION_BROKER_IDENTITY_UNAVAILABLE");
  }finally{CloseHandle(snapshot);}
 }
 [DllImport("kernel32.dll")] static extern uint GetProcessId(IntPtr process);
 [DllImport("kernel32.dll")] static extern uint WaitForSingleObject(IntPtr handle,uint timeout);
 [DllImport("kernel32.dll")] static extern bool ProcessIdToSessionId(uint pid,out uint session);
 [DllImport("kernel32.dll",SetLastError=true)] static extern bool GetProcessInformation(IntPtr process,int kind,out uint value,uint size);
 [DllImport("kernel32.dll")] static extern void SetLastError(uint error);
 [DllImport("advapi32.dll",SetLastError=true)] static extern bool OpenProcessToken(IntPtr process,uint access,out IntPtr token);
 [DllImport("advapi32.dll",SetLastError=true)] static extern bool GetTokenInformation(IntPtr token,int kind,IntPtr data,uint size,out uint needed);
 [DllImport("advapi32.dll",CharSet=CharSet.Unicode,SetLastError=true)] static extern bool ConvertStringSecurityDescriptorToSecurityDescriptor(string descriptor,uint revision,out IntPtr security,out uint size);
 [DllImport("kernel32.dll")] static extern IntPtr LocalFree(IntPtr ptr);
 [StructLayout(LayoutKind.Sequential)] struct SECURITY_ATTRIBUTES {
  public int length;public IntPtr security;[MarshalAs(UnmanagedType.Bool)] public bool inherit;
 }
 [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)] static extern SafePipeHandle CreateNamedPipe(string name,uint access,uint mode,uint instances,uint output,uint input,uint timeout,ref SECURITY_ATTRIBUTES attributes);
 [DllImport("kernel32.dll",SetLastError=true)] static extern bool GetNamedPipeClientProcessId(SafePipeHandle pipe,out uint pid);
 [DllImport("kernel32.dll",SetLastError=true)] static extern bool GetNamedPipeServerProcessId(SafePipeHandle pipe,out uint pid);
 [StructLayout(LayoutKind.Sequential,CharSet=CharSet.Unicode)] struct SHELLEXECUTEINFO {
  public int size; public uint mask; public IntPtr hwnd;
  public string verb,file,parameters,directory;public int show;public IntPtr instance,idList;public string className;
  public IntPtr classKey;public uint hotKey;public IntPtr iconOrMonitor,process;
 }
 [DllImport("shell32.dll",CharSet=CharSet.Unicode,SetLastError=true)] static extern bool ShellExecuteEx(ref SHELLEXECUTEINFO info);

 sealed class NativeFailure : Exception {
  public readonly bool MayHaveRun;
  public readonly Dictionary<string,object> Details;
  public NativeFailure(string code,bool mayHaveRun=false,Dictionary<string,object> details=null):base(code) {
   MayHaveRun=mayHaveRun;Details=details??D();
  }
 }
 sealed class TokenFacts {
  public string Sid;
  public int Integrity,Session;
  public bool Elevated,UIAccess,Protected;
 }

 static T TokenField<T>(IntPtr token,int kind,Func<IntPtr,T> read) {
  uint size;
  GetTokenInformation(token,kind,IntPtr.Zero,0,out size);
  if(size==0||size>65536)throw new NativeFailure("TOKEN_QUERY_UNAVAILABLE");
  IntPtr memory=Marshal.AllocHGlobal((int)size);
  try{
   if(!GetTokenInformation(token,kind,memory,size,out size))throw new NativeFailure("TOKEN_QUERY_UNAVAILABLE");
   return read(memory);
  }finally{Marshal.FreeHGlobal(memory);}
 }
 static TokenFacts Token(IntPtr process) {
  IntPtr token;
  if(!OpenProcessToken(process,8,out token))throw new NativeFailure("TOKEN_QUERY_UNAVAILABLE");
  try{
   uint protection;
   if(!GetProcessInformation(process,7,out protection,4))throw new NativeFailure("PROCESS_PROTECTION_UNAVAILABLE");
   return new TokenFacts {
    Sid=TokenField(token,1,p=>new SecurityIdentifier(Marshal.ReadIntPtr(p)).Value),
    Integrity=TokenField(token,25,p=>{
     var sid=new SecurityIdentifier(Marshal.ReadIntPtr(p)).Value;
     return Int32.Parse(sid.Substring(sid.LastIndexOf('-')+1),System.Globalization.CultureInfo.InvariantCulture);
    }),
    Session=TokenField(token,12,Marshal.ReadInt32),
    Elevated=TokenField(token,20,p=>Marshal.ReadInt32(p)!=0),
    UIAccess=TokenField(token,26,p=>Marshal.ReadInt32(p)!=0),
    Protected=protection!=0xfffffffe
   };
  }finally{CloseHandle(token);}
 }
 static bool SystemIdentity(TokenFacts token) {
  return token.Integrity>=0x4000||token.Session==0||token.Protected||
   token.Sid=="S-1-5-18"||token.Sid=="S-1-5-19"||token.Sid=="S-1-5-20";
 }
 static Dictionary<string,object> WindowAccess(uint pid,long start) {
  var access=D("status","TOKEN_QUERY_UNAVAILABLE");
  IntPtr process=OpenProcess(0x1000,false,pid);
  try {
   if(process==IntPtr.Zero||start==0||ProcessStart(process)!=start)return access;
   var self=Token(GetCurrentProcess());var target=Token(process);uint session;
   bool sameUser=self.Sid==target.Sid;
   bool sameSession=self.Session==target.Session&&ProcessIdToSessionId(pid,out session)&&session==(uint)target.Session;
   string status=SystemIdentity(self)||SystemIdentity(target)?"PROTECTED_PROCESS_UNSUPPORTED":!sameUser?"OTHER_USER_UNSUPPORTED":!sameSession?"OTHER_SESSION_UNSUPPORTED":self.Integrity<target.Integrity?"ELEVATION_REQUIRED":"available";
   return D("status",status,"same_user",sameUser,"same_session",sameSession,
    "worker_integrity_rid",self.Integrity,"worker_elevated",self.Elevated,"worker_ui_access",self.UIAccess,
    "target_integrity_rid",target.Integrity,"target_elevated",target.Elevated,"target_protected",target.Protected);
  }catch(NativeFailure error){access["status"]=error.Message;return access;}
  finally{if(process!=IntPtr.Zero)CloseHandle(process);}
 }
 static Dictionary<string,object> CheckMutationTarget(Dictionary<string,object> args,IntPtr target) {
  WriteGuard(target,S(args,"mode"));
  uint pid;GetWindowThreadProcessId(target,out pid);
  var expected=(Dictionary<string,object>)args["target"];
  var access=WindowAccess(pid,Convert.ToInt64(expected["process_start"]));
  string status=S(access,"status");
  if(status!="available"&&status!="ELEVATION_REQUIRED")throw new NativeFailure(status,false,D("access",access));
  return access;
 }

 static long EpochMilliseconds() {
  return (long)(DateTime.UtcNow-new DateTime(1970,1,1,0,0,0,DateTimeKind.Utc)).TotalMilliseconds;
 }
 static int Remaining(long deadline) {
  long difference=deadline-EpochMilliseconds();
  if(difference<=0)throw new NativeFailure("ELEVATION_REQUEST_EXPIRED");
  return (int)Math.Min(difference,60000);
 }
 static string FileHash(Stream file) {
  using(var sha=SHA256.Create())return BitConverter.ToString(sha.ComputeHash(file)).Replace("-","").ToLowerInvariant();
 }
 static string ByteHash(byte[] data) {
  using(var sha=SHA256.Create())return BitConverter.ToString(sha.ComputeHash(data)).Replace("-","").ToLowerInvariant();
 }
 static string CurrentExe() {return System.Reflection.Assembly.GetExecutingAssembly().Location;}
 static string ProcessImage(IntPtr process) {
  var path=new StringBuilder(32768);int count=path.Capacity;
  if(!QueryFullProcessImageName(process,0,path,ref count))throw new NativeFailure("ELEVATION_PEER_UNAVAILABLE");
  return path.ToString();
 }
 static void VerifyPeer(IntPtr peer,uint pid,long start,TokenFacts self,bool high) {
  if(peer==IntPtr.Zero||GetProcessId(peer)!=pid||ProcessStart(peer)!=start||start==0||WaitForSingleObject(peer,0)!=258)
   throw new NativeFailure("ELEVATION_PEER_UNAVAILABLE");
  var facts=Token(peer);uint session;
  if(SystemIdentity(facts)||facts.Sid!=self.Sid||facts.Session!=self.Session||
    !ProcessIdToSessionId(pid,out session)||session!=(uint)self.Session||
    (high&&(!facts.Elevated||facts.Integrity<0x3000)))
   throw new NativeFailure("ELEVATION_PEER_TOKEN_MISMATCH");
 }
 static void VerifyWorkerPeer(IntPtr peer,uint pid,long start,TokenFacts self,bool high) {
  VerifyPeer(peer,pid,start,self,high);
  if(!String.Equals(ProcessImage(peer),CurrentExe(),StringComparison.OrdinalIgnoreCase))
   throw new NativeFailure("ELEVATION_PEER_IMAGE_MISMATCH");
 }
 static void NoReparseExe(string path) {
  if(String.IsNullOrEmpty(path)||!Path.IsPathRooted(path)||path.StartsWith(@"\\")||
    !String.Equals(Path.GetFileName(path),"CoworkWorker.exe",StringComparison.OrdinalIgnoreCase))
   throw new NativeFailure("ELEVATION_HELPER_PATH_INVALID");
  string part=path;
  while(!String.IsNullOrEmpty(part)){
   if((File.GetAttributes(part)&FileAttributes.ReparsePoint)!=0)throw new NativeFailure("ELEVATION_HELPER_PATH_INVALID");
   part=Path.GetDirectoryName(part);
  }
  if(File.Exists(path+".config"))throw new NativeFailure("ELEVATION_HELPER_CONFIG_UNEXPECTED");
 }
 static NamedPipeServerStream CreateElevationPipe(string name,TokenFacts self) {
  IntPtr security;uint size;
  // Only this Windows user, administrators and SYSTEM; never a remote endpoint.
  string sddl="D:P(A;;GA;;;"+self.Sid+")(A;;GA;;;SY)(A;;GA;;;BA)";
  if(!ConvertStringSecurityDescriptorToSecurityDescriptor(sddl,1,out security,out size))
   throw new NativeFailure("ELEVATION_PIPE_ACL_FAILED");
  try{
   var attributes=new SECURITY_ATTRIBUTES {length=Marshal.SizeOf(typeof(SECURITY_ATTRIBUTES)),security=security,inherit=false};
   var handle=CreateNamedPipe(@"\\.\pipe\"+name,0x40080003,8,1,65536,65536,0,ref attributes);
   if(handle.IsInvalid){handle.Dispose();throw new NativeFailure("ELEVATION_PIPE_CREATE_FAILED");}
   try{return new NamedPipeServerStream(PipeDirection.InOut,true,false,handle);}
   catch{handle.Dispose();throw;}
  }finally{LocalFree(security);}
 }
 static void AwaitPipe(IAsyncResult result,long deadline) {
  if(!result.AsyncWaitHandle.WaitOne(Remaining(deadline)))throw new NativeFailure("ELEVATION_PIPE_TIMEOUT");
 }
 static byte[] ReadExact(Stream pipe,int length,long deadline) {
  byte[] data=new byte[length];int offset=0;
  while(offset<length){
   var pending=pipe.BeginRead(data,offset,length-offset,null,null);AwaitPipe(pending,deadline);
   int count=pipe.EndRead(pending);if(count<=0)throw new NativeFailure("ELEVATION_PIPE_CLOSED");
   offset+=count;
  }
  return data;
 }
 static byte[] ReceivePipe(Stream pipe,long deadline) {
  int length=BitConverter.ToInt32(ReadExact(pipe,4,deadline),0);
  if(length<1||length>1000000)throw new NativeFailure("ELEVATION_PIPE_MESSAGE_INVALID");
  return ReadExact(pipe,length,deadline);
 }
 static void SendPipe(Stream pipe,byte[] data,long deadline) {
  if(data.Length<1||data.Length>1000000)throw new NativeFailure("ELEVATION_PIPE_MESSAGE_INVALID");
  byte[] frame=new byte[data.Length+4];
  Buffer.BlockCopy(BitConverter.GetBytes(data.Length),0,frame,0,4);Buffer.BlockCopy(data,0,frame,4,data.Length);
  var pending=pipe.BeginWrite(frame,0,frame.Length,null,null);AwaitPipe(pending,deadline);pipe.EndWrite(pending);
 }
 static byte[] JsonBytes(Dictionary<string,object> value){return Encoding.UTF8.GetBytes(serializer.Serialize(value));}
 static Dictionary<string,object> ParseBytes(byte[] bytes){return serializer.Deserialize<Dictionary<string,object>>(new UTF8Encoding(false,true).GetString(bytes));}
 static readonly string NoncePattern="^[a-f0-9]{32}$";
 static readonly string HashPattern="^[a-f0-9]{64}$";
 static bool Matches(string value,string pattern){return System.Text.RegularExpressions.Regex.IsMatch(value,pattern);}
 static bool NativeElevatable(Dictionary<string,object> args) {
  if(S(args,"mode")!="shared")return false;
  if(S(args,"op")=="close")return true;
  if(S(args,"op")=="snapshot"){
   if(S(args,"backend")!="native"||I(args,"max_nodes",150)<1||I(args,"max_nodes",150)>300)return false;
   // This elevated entry can only inspect a bound native window. No paths or other operations.
   var allowed=new HashSet<string>{"op","desktop","mode","target","backend","max_nodes","dispatch_deadline","broker_pid","broker_start","request_elevation","helper_sha256","channel_binding"};
   foreach(string key in args.Keys)if(!allowed.Contains(key))return false;
   return args.ContainsKey("target");
  }
  if(S(args,"op")!="action")return false;
  var node=(Dictionary<string,object>)args["node"];
  var locator=(Dictionary<string,object>)node["locator"];
  return S(locator,"kind")=="native"&&(S(args,"action")=="set_value"||S(args,"action")=="invoke"||S(args,"action")=="toggle");
 }

 static Dictionary<string,object> Elevate(Dictionary<string,object> args,Dictionary<string,object> access,IntPtr target) {
  if(!NativeElevatable(args))throw new NativeFailure("ELEVATION_NATIVE_SHARED_ONLY",false,D("access",access));
  if(Convert.ToInt32(access["target_integrity_rid"])!=0x3000)throw new NativeFailure("ELEVATION_TARGET_LEVEL_UNSUPPORTED",false,D("access",access));
  // Revalidate the exact selected control before asking the OS for elevation.
  if(S(args,"op")=="action")ValidateControl(args,target,true);
  var self=Token(GetCurrentProcess());
  long deadline=Convert.ToInt64(args["dispatch_deadline"]);
  Remaining(deadline);
  if(deadline-EpochMilliseconds()>45000)throw new NativeFailure("ELEVATION_REQUEST_DEADLINE_INVALID");
  uint brokerPid=Convert.ToUInt32(args["broker_pid"]);long brokerStart=Convert.ToInt64(args["broker_start"]);
  if(CreatorPid()!=brokerPid)throw new NativeFailure("ELEVATION_BROKER_PID_MISMATCH");
  IntPtr broker=OpenProcess(0x101000,false,brokerPid),child=IntPtr.Zero;bool sent=false;bool mutating=S(args,"op")!="snapshot";
  try{
   VerifyPeer(broker,brokerPid,brokerStart,self,false);
   string nonce=Guid.NewGuid().ToString("N"),name="CodexCowork-"+nonce;
   var payload=new Dictionary<string,object>(args);
   payload.Remove("request_elevation");payload.Remove("helper_sha256");
   // This salt stays inside the connected pipe, so the public hash does not expose a password guessing oracle.
   payload["channel_binding"]=Guid.NewGuid().ToString("N");
   byte[] raw=JsonBytes(payload);string hash=ByteHash(raw);
   string exe=CurrentExe();NoReparseExe(exe);
   using(var locked=new FileStream(exe,FileMode.Open,FileAccess.Read,FileShare.Read))
   using(var pipe=CreateElevationPipe(name,self)){
    if(FileHash(locked)!=S(args,"helper_sha256"))throw new NativeFailure("ELEVATION_HELPER_HASH_MISMATCH");
    var launch=new SHELLEXECUTEINFO {size=Marshal.SizeOf(typeof(SHELLEXECUTEINFO)),mask=0x540,verb="runas",file=exe,
      parameters="--elevated-pipe "+nonce+" "+hash+" "+GetCurrentProcessId()+" "+ProcessStart(GetCurrentProcess())+" "+deadline,
      directory=Path.GetDirectoryName(exe),show=0};
    SetLastError(0);bool launched=ShellExecuteEx(ref launch);int error=Marshal.GetLastWin32Error();
    child=launch.process;
    if(!launched)throw new NativeFailure(error==1223?"ELEVATION_CANCELLED":"ELEVATION_LAUNCH_FAILED",false,D("win32_error",error));
    Remaining(deadline);
    if(child==IntPtr.Zero)throw new NativeFailure("ELEVATION_CHILD_HANDLE_MISSING");
    uint childPid=GetProcessId(child);long childStart=ProcessStart(child);
    VerifyWorkerPeer(child,childPid,childStart,self,true);
    int elevatedRid=Token(child).Integrity;
    var pending=pipe.BeginWaitForConnection(null,null);AwaitPipe(pending,deadline);pipe.EndWaitForConnection(pending);
    uint connected;
    if(!GetNamedPipeClientProcessId(pipe.SafePipeHandle,out connected)||connected!=childPid)
     throw new NativeFailure("ELEVATION_CLIENT_PID_MISMATCH");
    VerifyWorkerPeer(child,childPid,childStart,self,true);
    VerifyPeer(broker,brokerPid,brokerStart,self,false);
    Remaining(deadline);
    // Dispatch only after the exact elevated process has connected and both peers are still live.
    sent=true;
    SendPipe(pipe,raw,deadline);
    var receipt=ParseBytes(ReceivePipe(pipe,deadline+12000));
    if(S(receipt,"nonce")!=nonce||S(receipt,"request_sha256")!=hash||Convert.ToUInt32(receipt["pid"])!=childPid||Convert.ToInt64(receipt["process_start"])!=childStart)
     throw new NativeFailure("ELEVATION_RECEIPT_MISMATCH",mutating);
    var response=(Dictionary<string,object>)receipt["response"];
    response["elevation"]=D("used",true,"uac_requested",true,"worker_integrity_rid",elevatedRid,"target_access_before",access);
    if(Convert.ToBoolean(response["ok"]))((Dictionary<string,object>)response["data"])["elevation"]=response["elevation"];
    return response;
   }
  }catch(NativeFailure error){
   if(sent)throw new NativeFailure(error.Message,mutating,error.Details);
   throw;
  }catch(Exception){throw new NativeFailure("ELEVATION_TRANSPORT_FAILED",sent&&mutating);}
  finally{if(child!=IntPtr.Zero)CloseHandle(child);if(broker!=IntPtr.Zero)CloseHandle(broker);}
 }

 // These handles refer to the exact processes authenticated over the active pipe.
 static IntPtr elevatedServer=IntPtr.Zero,elevatedBroker=IntPtr.Zero;
 static long elevatedDeadline;
 static void ElevationDispatchGuard() {
  if(elevatedServer==IntPtr.Zero)return;
  Remaining(elevatedDeadline);
  if(WaitForSingleObject(elevatedServer,0)!=258||WaitForSingleObject(elevatedBroker,0)!=258)
   throw new NativeFailure("ELEVATION_BROKER_GONE");
 }
 static void ElevatedEntry(string[] command) {
  IntPtr server=IntPtr.Zero,broker=IntPtr.Zero;
  try {
   if(command.Length!=6||command[0]!="--elevated-pipe"||!Matches(command[1],NoncePattern)||!Matches(command[2],HashPattern))return;
   uint serverPid=UInt32.Parse(command[3]);long serverStart=Int64.Parse(command[4]),deadline=Int64.Parse(command[5]);
   if(deadline-EpochMilliseconds()>45000)return;
   var self=Token(GetCurrentProcess());
   if(SystemIdentity(self)||!self.Elevated||self.Integrity!=0x3000)return;
   Remaining(deadline);
   // Identification SQOS prevents the medium pipe server impersonating this elevated token.
   using(var pipe=new NamedPipeClientStream(".","CodexCowork-"+command[1],PipeDirection.InOut,PipeOptions.Asynchronous,TokenImpersonationLevel.Identification)) {
    pipe.Connect(Remaining(deadline));
    uint connected;
    if(!GetNamedPipeServerProcessId(pipe.SafePipeHandle,out connected)||connected!=serverPid)return;
    server=OpenProcess(0x101000,false,serverPid);
    VerifyWorkerPeer(server,serverPid,serverStart,self,false);
    byte[] raw=ReceivePipe(pipe,deadline);
    if(ByteHash(raw)!=command[2])return;
    var args=ParseBytes(raw);
    if(!NativeElevatable(args)||args.ContainsKey("request_elevation")||Convert.ToInt64(args["dispatch_deadline"])!=deadline||
      !Matches(S(args,"channel_binding"),NoncePattern))return;
    uint brokerPid=Convert.ToUInt32(args["broker_pid"]);long brokerStart=Convert.ToInt64(args["broker_start"]);
    broker=OpenProcess(0x101000,false,brokerPid);VerifyPeer(broker,brokerPid,brokerStart,self,false);
    elevatedServer=server;elevatedBroker=broker;elevatedDeadline=deadline;
    ElevationDispatchGuard();
    var response=RunRequest(args,true);
    var receipt=D("nonce",command[1],"request_sha256",command[2],"pid",GetCurrentProcessId(),
      "process_start",ProcessStart(GetCurrentProcess()),"response",response);
    SendPipe(pipe,JsonBytes(receipt),deadline+12000);
   }
  }catch(Exception){/* Parent conservatively records an absent receipt as unknown after dispatch. */}
  finally{if(server!=IntPtr.Zero)CloseHandle(server);if(broker!=IntPtr.Zero)CloseHandle(broker);}
 }
}
