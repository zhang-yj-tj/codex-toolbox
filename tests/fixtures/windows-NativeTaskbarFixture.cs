using System;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
public static class NativeFixture {
    delegate IntPtr WndProc(IntPtr h,uint m,IntPtr w,IntPtr l);
    static WndProc callback=Proc; static string folder; static IntPtr edit;
    [StructLayout(LayoutKind.Sequential,CharSet=CharSet.Unicode)] struct WNDCLASSEX {
        public uint cbSize,style; public WndProc lpfnWndProc; public int cbClsExtra,cbWndExtra;
        public IntPtr hInstance,hIcon,hCursor,hbrBackground; public string lpszMenuName,lpszClassName; public IntPtr hIconSm;
    }
    [StructLayout(LayoutKind.Sequential)] struct MSG {public IntPtr hwnd;public uint message;public IntPtr wParam,lParam;public uint time;public int x,y;public uint lPrivate;}
    [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern ushort RegisterClassEx(ref WNDCLASSEX c);
    [DllImport("kernel32.dll",CharSet=CharSet.Unicode)] static extern IntPtr GetModuleHandle(string s);
    [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern IntPtr CreateWindowEx(uint ex,string cls,string text,uint style,int x,int y,int w,int h,IntPtr parent,IntPtr menu,IntPtr instance,IntPtr param);
    [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr h,int c);
    [DllImport("user32.dll")] static extern bool UpdateWindow(IntPtr h);
    [DllImport("user32.dll")] static extern int GetMessage(out MSG m,IntPtr h,uint min,uint max);
    [DllImport("user32.dll")] static extern bool TranslateMessage(ref MSG m);
    [DllImport("user32.dll")] static extern IntPtr DispatchMessage(ref MSG m);
    [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern IntPtr DefWindowProc(IntPtr h,uint m,IntPtr w,IntPtr l);
    [DllImport("user32.dll")] static extern bool DestroyWindow(IntPtr h);
    [DllImport("user32.dll")] static extern void PostQuitMessage(int code);
    [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern int GetWindowText(IntPtr h,StringBuilder s,int size);
    [DllImport("user32.dll")] static extern UIntPtr SetTimer(IntPtr h,UIntPtr id,uint ms,IntPtr proc);
    static IntPtr Proc(IntPtr h,uint m,IntPtr w,IntPtr l) {
        if(m==0x111 && (w.ToInt64()&0xffff)==1002) {var sb=new StringBuilder(512);GetWindowText(edit,sb,512);File.WriteAllText(Path.Combine(folder,"committed.txt"),sb.ToString());return IntPtr.Zero;}
        if(m==0x10 || m==0x113) {DestroyWindow(h);return IntPtr.Zero;}
        if(m==2) {File.WriteAllText(Path.Combine(folder,"fixture-closed.txt"),"closed");PostQuitMessage(0);return IntPtr.Zero;}
        return DefWindowProc(h,m,w,l);
    }
    [STAThread] public static void Main(string[] args) {
        folder=args[0]; var instance=GetModuleHandle(null); var c=new WNDCLASSEX();
        c.cbSize=(uint)Marshal.SizeOf(c);c.lpfnWndProc=callback;c.hInstance=instance;c.hbrBackground=new IntPtr(6);c.lpszClassName="CodexNativeBackgroundFixture";
        if(RegisterClassEx(ref c)==0)throw new Exception("RegisterClassEx failed");
        var h=CreateWindowEx(0x00040000,c.lpszClassName,"Codex native background fixture",0x00cf0000,30,30,470,240,IntPtr.Zero,IntPtr.Zero,instance,IntPtr.Zero);
        if(h==IntPtr.Zero)throw new Exception("CreateWindowEx failed");
        edit=CreateWindowEx(0x200,"EDIT","initial",0x50010080,20,20,380,28,h,new IntPtr(1001),instance,IntPtr.Zero);
        CreateWindowEx(0,"BUTTON","Commit background value",0x50010000,20,65,210,36,h,new IntPtr(1002),instance,IntPtr.Zero);
        CreateWindowEx(0,"STATIC","Native background fixture",0x50000000,20,120,380,32,h,new IntPtr(1003),instance,IntPtr.Zero);
        ShowWindow(h,4);UpdateWindow(h);SetTimer(h,new UIntPtr(1),60000,IntPtr.Zero);
        File.WriteAllText(Path.Combine(folder,"fixture-ready.txt"),h.ToInt64().ToString());
        MSG msg;while(GetMessage(out msg,IntPtr.Zero,0,0)>0){TranslateMessage(ref msg);DispatchMessage(ref msg);}
    }
}
