// Original launcher. Build as a Windows GUI subsystem executable; all communication uses inherited native pipes.
using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading.Tasks;

static class NativeLauncher {
    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    struct ProcessEntry {
        public uint Size, Usage, ProcessId;
        public IntPtr DefaultHeapId;
        public uint ModuleId, Threads, ParentProcessId;
        public int BasePriority;
        public uint Flags;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 260)] public string Executable;
    }

    [DllImport("kernel32.dll", SetLastError = true)] static extern IntPtr CreateToolhelp32Snapshot(uint flags, uint processId);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, ExactSpelling = true)] static extern bool Process32FirstW(IntPtr snapshot, ref ProcessEntry entry);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, ExactSpelling = true)] static extern bool Process32NextW(IntPtr snapshot, ref ProcessEntry entry);
    [DllImport("kernel32.dll", SetLastError = true)] static extern IntPtr OpenProcess(uint access, bool inherit, uint processId);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true, ExactSpelling = true)] static extern bool QueryFullProcessImageNameW(IntPtr process, uint flags, StringBuilder path, ref uint length);
    [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr handle);

    static uint ParentOf(uint processId) {
        IntPtr snapshot = CreateToolhelp32Snapshot(2, 0);
        if (snapshot == new IntPtr(-1)) return 0;
        try {
            ProcessEntry entry = new ProcessEntry();
            entry.Size = (uint)Marshal.SizeOf(typeof(ProcessEntry));
            if (!Process32FirstW(snapshot, ref entry)) return 0;
            do {
                if (entry.ProcessId == processId) return entry.ParentProcessId;
            } while (Process32NextW(snapshot, ref entry));
            return 0;
        } finally { CloseHandle(snapshot); }
    }

    static string ImagePath(uint processId) {
        IntPtr handle = OpenProcess(0x1000, false, processId);
        if (handle == IntPtr.Zero) return "";
        try {
            StringBuilder path = new StringBuilder(32768);
            uint length = (uint)path.Capacity;
            return QueryFullProcessImageNameW(handle, 0, path, ref length) ? path.ToString() : "";
        } finally { CloseHandle(handle); }
    }

    static bool CalledByBrowser() {
        uint ancestor = ParentOf((uint)Process.GetCurrentProcess().Id);
        string windows = Environment.GetFolderPath(Environment.SpecialFolder.Windows);
        string systemCmd = Path.Combine(windows, "System32", "cmd.exe");
        string wowCmd = Path.Combine(windows, "SysWOW64", "cmd.exe");
        for (int i = 0; i < 8 && ancestor != 0; i++) {
            string actual = ImagePath(ancestor);
            if (String.Equals(actual, LocalConfig.BrowserExecutable, StringComparison.OrdinalIgnoreCase)) return true;
            // Chromium may use the system command interpreter as the immediate native-host launcher.
            // Accept only that known intermediary, not arbitrary ancestors of an unrelated browser.
            if (!String.Equals(actual, systemCmd, StringComparison.OrdinalIgnoreCase) &&
                !String.Equals(actual, wowCmd, StringComparison.OrdinalIgnoreCase)) return false;
            uint next = ParentOf(ancestor);
            if (next == ancestor) break;
            ancestor = next;
        }
        return false;
    }

    // Windows CreateProcess quoting, including trailing backslashes and quotes.
    static string Quote(string arg) {
        StringBuilder result = new StringBuilder("\"");
        int slashes = 0;
        foreach (char c in arg) {
            if (c == '\\') { slashes++; continue; }
            if (c == '"') result.Append('\\', slashes * 2 + 1).Append(c);
            else result.Append('\\', slashes).Append(c);
            slashes = 0;
        }
        result.Append('\\', slashes * 2).Append('"');
        return result.ToString();
    }

    static byte[] ReadExactly(Stream input, int length) {
        byte[] result = new byte[length];
        int offset = 0;
        while (offset < length) {
            int amount = input.Read(result, offset, length - offset);
            if (amount == 0) throw new EndOfStreamException();
            offset += amount;
        }
        return result;
    }

    static byte[] ReadFrame(Stream input, int limit) {
        byte[] header = ReadExactly(input, 4);
        uint size = BitConverter.ToUInt32(header, 0);
        if (size == 0 || size > limit) throw new InvalidDataException();
        byte[] body = ReadExactly(input, (int)size);
        byte[] result = new byte[4 + body.Length];
        Buffer.BlockCopy(header, 0, result, 0, 4);
        Buffer.BlockCopy(body, 0, result, 4, body.Length);
        return result;
    }

    static void Error(Stream output, string code) {
        byte[] data = Encoding.UTF8.GetBytes("{\"ok\":false,\"error\":\"" + code + "\"}");
        byte[] header = BitConverter.GetBytes(data.Length);
        output.Write(header, 0, header.Length);
        output.Write(data, 0, data.Length);
        output.Flush();
    }

    static int Main(string[] args) {
        Stream output = Console.OpenStandardOutput();
        try {
            if (!CalledByBrowser()) { Error(output, "NATIVE_BROWSER_UNVERIFIED"); return 1; }
            if (!File.Exists(LocalConfig.Python)) { Error(output, "NATIVE_PYTHON_MISSING"); return 1; }
            if (!File.Exists(LocalConfig.Entry)) { Error(output, "NATIVE_ENTRY_MISSING"); return 1; }
            if (!File.Exists(LocalConfig.Node)) { Error(output, "NATIVE_RECEIVER_START_FAILED"); return 1; }
            Task<byte[]> incoming = Task.Factory.StartNew(() => ReadFrame(Console.OpenStandardInput(), 16 * 1024));
            try {
                if (!incoming.Wait(10000)) { Error(output, "NATIVE_REQUEST_TIMEOUT"); return 1; }
            } catch (AggregateException) { Error(output, "NATIVE_FRAME_INVALID"); return 1; }
            byte[] request = incoming.Result;
            StringBuilder command = new StringBuilder();
            foreach (string arg in new string[] { "-B", "-E", "-s", LocalConfig.Entry, "--home", LocalConfig.Home,
                     "--native-host", "--native-browser", LocalConfig.Browser, "--native-namespace", LocalConfig.Namespace,
                     "--native-stamp", LocalConfig.Stamp }) command.Append(Quote(arg)).Append(' ');
            foreach (string arg in args) command.Append(Quote("--native-caller=" + arg)).Append(' ');
            ProcessStartInfo start = new ProcessStartInfo(LocalConfig.Python, command.ToString());
            start.UseShellExecute = false;
            start.EnvironmentVariables["ISOLATED_BROWSER_NODE"] = LocalConfig.Node;
            start.CreateNoWindow = true;
            start.RedirectStandardInput = true;
            start.RedirectStandardOutput = true;
            start.RedirectStandardError = true;
            start.WorkingDirectory = Path.GetDirectoryName(LocalConfig.Entry);
            Process launched;
            try { launched = Process.Start(start); }
            catch (Exception) { Error(output, "NATIVE_CHILD_START_FAILED"); return 1; }
            if (launched == null) { Error(output, "NATIVE_CHILD_START_FAILED"); return 1; }
            using (Process child = launched) {
                try {
                    // Drain stderr silently. It may never go to a browser UI or persistent log.
                    child.BeginErrorReadLine();
                    Task<byte[]> reply = Task.Factory.StartNew(() => {
                        child.StandardInput.BaseStream.Write(request, 0, request.Length);
                        child.StandardInput.BaseStream.Flush();
                        child.StandardInput.Close();
                        return ReadFrame(child.StandardOutput.BaseStream, 64 * 1024);
                    });
                    try {
                        if (!reply.Wait(20000) || !child.WaitForExit(3000)) {
                            Error(output, "NATIVE_CONNECTION_TIMEOUT"); return 1;
                        }
                    } catch (AggregateException) { Error(output, "NATIVE_CHILD_RESPONSE_INVALID"); return 1; }
                    byte[] response = reply.Result;
                    output.Write(response, 0, response.Length);
                    output.Flush();
                } finally {
                    if (!child.HasExited) {
                        try { child.Kill(); } catch (InvalidOperationException) { }
                    }
                }
            }
            return 0;
        } catch (Exception) {
            try { Error(output, "NATIVE_CONNECTION_FAILED"); } catch (Exception) { }
            return 1;
        }
    }
}
