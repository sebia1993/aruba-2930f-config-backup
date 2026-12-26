// Installed application entry point. This file is also compiled into the public
// launcher so both entry points validate exactly the same application arguments.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.AccessControl;
using System.Security.Principal;
using System.Text;
using System.Threading;
using System.Windows.Forms;

internal static class AppLauncher
{
    internal sealed class UnsafePathException : IOException
    {
        internal UnsafePathException() : base("설치 또는 데이터 경로에 연결된 폴더가 있어 안전하게 진행할 수 없습니다.") { }
    }

    internal sealed class MaintenanceBusyException : IOException
    {
        internal MaintenanceBusyException() : base("설치 또는 제거 작업이 진행 중입니다. 완료된 뒤 다시 실행하세요.") { }
    }

    internal sealed class MaintenanceGuard : IDisposable
    {
        private Mutex handle;
        internal MaintenanceGuard()
        {
            var candidate = new Mutex(false, ProductConfig.AppMutex + ".Maintenance");
            bool acquired;
            try
            {
                try { acquired = candidate.WaitOne(0); }
                catch (AbandonedMutexException) { acquired = true; }
                if (!acquired) throw new MaintenanceBusyException();
                handle = candidate;
            }
            catch { candidate.Dispose(); throw; }
        }
        public void Dispose()
        {
            if (handle == null) return;
            handle.ReleaseMutex();
            handle.Dispose();
            handle = null;
        }
    }

    internal static MaintenanceGuard AcquireMaintenance() { return new MaintenanceGuard(); }

    internal static void RequireCompletedInstallation(string root)
    {
        string marker = Path.Combine(root, "INSTALLING.txt");
        EnsureNoReparsePoints(marker);
        try { File.GetAttributes(marker); }
        catch (FileNotFoundException) { return; }
        catch (DirectoryNotFoundException) { return; }
        throw new InvalidDataException("이전 설치가 완료되지 않아 앱을 열지 않았습니다. 같은 버전 이상의 다운로드 EXE로 --repair를 실행하세요.");
    }

    internal sealed class Arguments
    {
        internal readonly string[] Values;
        internal readonly bool Diagnostic;
        internal readonly string DataDirectory;
        internal Arguments(string[] values, bool diagnostic, string dataDirectory)
        {
            Values = values; Diagnostic = diagnostic; DataDirectory = dataDirectory;
        }
    }

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool AttachConsole(uint processId);
    [DllImport("kernel32.dll")]
    private static extern IntPtr GetStdHandle(int handle);
    [DllImport("kernel32.dll")]
    private static extern uint GetFileType(IntPtr handle);

    internal static Arguments ParseArguments(string[] args)
    {
        return ParseArguments(args, Environment.CurrentDirectory, CanonicalProgramRoot(),
            Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location), CanonicalDataDirectory());
    }

    internal static Arguments ParsePublicArguments(string[] args)
    {
        string installed = CanonicalProgramRoot();
        return ParseArguments(args, Environment.CurrentDirectory, installed, installed, CanonicalDataDirectory());
    }

    internal static string CanonicalProgramRoot()
    {
        return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "Programs", ProductConfig.InstallSubdir);
    }

    internal static string CanonicalDataDirectory()
    {
        return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            ProductConfig.DataSubdir, "data");
    }

    private static bool InsideDirectory(string path, string directory)
    {
        string candidate = Path.GetFullPath(path).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
        string parent = Path.GetFullPath(directory).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
        return String.Equals(candidate, parent, StringComparison.OrdinalIgnoreCase) ||
            candidate.StartsWith(parent + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase);
    }

    private static string ResolveDataDirectory(string value, string caller, string installed, string runtime)
    {
        try
        {
            // Drive-relative paths depend on hidden per-drive working directories
            // and cannot safely preserve the original caller's path semantics.
            if (value.Length >= 2 && value[1] == ':' &&
                (value.Length < 3 || (value[2] != '\\' && value[2] != '/')))
                throw new ArgumentException("드라이브 문자 뒤에는 절대 경로를 지정하세요.");
            string full = Path.GetFullPath(Path.IsPathRooted(value) ? value : Path.Combine(caller, value));
            if (InsideDirectory(full, installed) || InsideDirectory(full, runtime))
                throw new ArgumentException("사용자 데이터는 프로그램 설치 폴더 밖에 저장해야 합니다. 다른 --data-dir 경로를 지정하세요.");
            EnsureNoReparsePoints(full);
            return full;
        }
        catch (UnsafePathException) { throw new ArgumentException("데이터 폴더 경로에는 연결 폴더를 사용할 수 없습니다."); }
        catch (NotSupportedException) { throw new ArgumentException("데이터 폴더 경로가 올바르지 않습니다."); }
        catch (PathTooLongException) { throw new ArgumentException("데이터 폴더 경로가 너무 깁니다."); }
    }

    internal static Arguments ParseArguments(string[] args, string callingDirectory,
        string canonicalProgramRoot, string runtimeRoot, string defaultDataDirectory)
    {
        if (args == null) throw new ArgumentException("실행 인수가 올바르지 않습니다.");
        var seen = new HashSet<string>(StringComparer.Ordinal);
        var values = new List<string>(args);
        bool diagnostic = false;
        string dataDirectory = null;
        for (int i = 0; i < args.Length; i++)
        {
            string option = args[i];
            if (option == null || !seen.Add(option))
                throw new ArgumentException("같은 실행 옵션을 두 번 지정할 수 없습니다.");
            if (option == "--version" || option == "--smoke-test")
                diagnostic = true;
            else if (option == "--no-browser") { }
            else if (option == "--port")
            {
                int port;
                if (++i >= args.Length || String.IsNullOrEmpty(args[i]) ||
                    args[i].Any(ch => ch < '0' || ch > '9') ||
                    !Int32.TryParse(args[i], NumberStyles.None, CultureInfo.InvariantCulture, out port) ||
                    port < 0 || port > 65535)
                    throw new ArgumentException("--port에는 0부터 65535까지의 정수를 지정하세요.");
            }
            else if (option == "--data-dir")
            {
                if (++i >= args.Length || String.IsNullOrWhiteSpace(args[i]) ||
                    args[i].StartsWith("--", StringComparison.Ordinal) || args[i].IndexOf('\0') >= 0)
                    throw new ArgumentException("--data-dir 뒤에 데이터 폴더 경로를 지정하세요.");
                dataDirectory = ResolveDataDirectory(args[i], callingDirectory, canonicalProgramRoot, runtimeRoot);
                values[i] = dataDirectory;
            }
            else
                throw new ArgumentException("지원하지 않는 실행 옵션입니다. 설치 옵션은 다운로드 EXE에 지정하세요.");
        }
        if (seen.Contains("--version") && args.Length != 1)
            throw new ArgumentException("--version은 다른 실행 옵션과 함께 사용할 수 없습니다.");
        if (!seen.Contains("--version") && dataDirectory == null)
        {
            dataDirectory = ResolveDataDirectory(defaultDataDirectory, callingDirectory, canonicalProgramRoot, runtimeRoot);
            values.Add("--data-dir");
            values.Add(dataDirectory);
        }
        return new Arguments(values.ToArray(), diagnostic, dataDirectory);
    }

    // Windows CommandLineToArgvW / CRT quoting, including trailing backslashes.
    internal static string Quote(string value)
    {
        if (value == null) throw new ArgumentNullException("value");
        var output = new StringBuilder("\"");
        int slashes = 0;
        foreach (char ch in value)
        {
            if (ch == '\\') { slashes++; continue; }
            output.Append('\\', ch == '"' ? slashes * 2 + 1 : slashes);
            output.Append(ch);
            slashes = 0;
        }
        return output.Append('\\', slashes * 2).Append('"').ToString();
    }

    internal static bool IsElevated()
    {
        using (WindowsIdentity identity = WindowsIdentity.GetCurrent())
            return new WindowsPrincipal(identity).IsInRole(WindowsBuiltInRole.Administrator);
    }

    internal static string DownloadMutexName()
    {
        using (WindowsIdentity identity = WindowsIdentity.GetCurrent())
        {
            if (identity.User == null) throw new InvalidOperationException("Windows 사용자 정보를 확인할 수 없습니다.");
            return ProductConfig.DownloadMutexPrefix + identity.User.Value;
        }
    }

    internal const string StartupEventVariable = ProductConfig.ProductId + "_LAUNCH_READY_EVENT";

    internal static string NewStartupEventName()
    {
        return DownloadMutexName() + ".Ready." + Guid.NewGuid().ToString("N");
    }

    internal static string ValidatedStartupEventName()
    {
        string name = Environment.GetEnvironmentVariable(StartupEventVariable);
        if (name == null) return null;
        string prefix = DownloadMutexName() + ".Ready.";
        Guid suffix;
        if (!name.StartsWith(prefix, StringComparison.Ordinal) ||
            !Guid.TryParseExact(name.Substring(prefix.Length), "N", out suffix)) return null;
        try { using (EventWaitHandle ready = EventWaitHandle.OpenExisting(name, EventWaitHandleRights.Modify)) { } }
        catch (WaitHandleCannotBeOpenedException) { return null; }
        catch (UnauthorizedAccessException) { return null; }
        return name;
    }

    internal static void ConfigureRuntimeHandoff(ProcessStartInfo start, bool diagnostic)
    {
        string name = ValidatedStartupEventName();
        start.EnvironmentVariables.Remove(StartupEventVariable);
        if (!diagnostic && name != null) start.EnvironmentVariables[StartupEventVariable] = name;
    }

    internal static void SignalStartup()
    {
        string name = ValidatedStartupEventName();
        if (name == null) return;
        try { using (EventWaitHandle ready = EventWaitHandle.OpenExisting(name, EventWaitHandleRights.Modify)) ready.Set(); }
        catch (WaitHandleCannotBeOpenedException) { } // The originating launcher may have closed.
        catch (UnauthorizedAccessException) { }
    }

    // Check every existing ancestor, including ancestors of a currently missing
    // install root. A junction must not redirect verification or maintenance.
    internal static void EnsureNoReparsePoints(string path)
    {
        string current = Path.GetFullPath(path);
        for (;;)
        {
            try
            {
                if ((File.GetAttributes(current) & FileAttributes.ReparsePoint) != 0)
                    throw new UnsafePathException();
            }
            catch (FileNotFoundException) { }
            catch (DirectoryNotFoundException) { }
            DirectoryInfo parent = Directory.GetParent(current);
            if (parent == null) break;
            current = parent.FullName;
        }
    }

    internal static bool WriteConsole(string message, bool error)
    {
        int handleId = error ? -12 : -11;
        IntPtr handle = GetStdHandle(handleId);
        if (handle == IntPtr.Zero || handle == new IntPtr(-1) || GetFileType(handle) == 0)
        {
            AttachConsole(UInt32.MaxValue);
            handle = GetStdHandle(handleId);
        }
        if (handle == IntPtr.Zero || handle == new IntPtr(-1) || GetFileType(handle) == 0) return false;
        try
        {
            uint type = GetFileType(handle);
            if (type == 1 || type == 3) // Disk or pipe: no attached console is required.
            {
                byte[] bytes = new UTF8Encoding(false).GetBytes(message + Environment.NewLine);
                using (Stream output = error ? Console.OpenStandardError() : Console.OpenStandardOutput())
                {
                    if (output == Stream.Null) return false;
                    output.Write(bytes, 0, bytes.Length);
                    output.Flush();
                }
                return true;
            }
            if (error) Console.Error.WriteLine(message); else Console.Out.WriteLine(message);
            return true;
        }
        catch (IOException) { return false; }
    }

    internal static void ConfigureDiagnosticOutput(Process process, Action<string, bool> write)
    {
        process.StartInfo.RedirectStandardOutput = true;
        process.StartInfo.RedirectStandardError = true;
        process.StartInfo.StandardOutputEncoding = Encoding.UTF8;
        process.StartInfo.StandardErrorEncoding = Encoding.UTF8;
        process.OutputDataReceived += delegate(object sender, DataReceivedEventArgs e) {
            if (e.Data != null) write(e.Data, false);
        };
        process.ErrorDataReceived += delegate(object sender, DataReceivedEventArgs e) {
            if (e.Data != null) write(e.Data, true);
        };
    }

    private static int Run(Arguments options)
    {
        string root = Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location);
        string python = Path.Combine(root, "runtime", options.Diagnostic ? "python.exe" : "pythonw.exe");
        string server = Path.Combine(root, "server.py");
        using (var gate = new Mutex(false, DownloadMutexName()))
        {
            bool acquired = false;
            Mutex lifetime = null;
            Process child = null;
            try
            {
                try { acquired = gate.WaitOne(TimeSpan.FromMinutes(3)); }
                catch (AbandonedMutexException) { acquired = true; }
                if (!acquired)
                    throw new TimeoutException("다른 설치 작업이 진행 중입니다. 완료된 뒤 다시 실행하세요.");
                using (var maintenance = AcquireMaintenance())
                {
                    EnsureNoReparsePoints(root);
                    EnsureNoReparsePoints(python);
                    EnsureNoReparsePoints(server);
                    if (options.DataDirectory != null) EnsureNoReparsePoints(options.DataDirectory);
                    RequireCompletedInstallation(root);
                    if (!File.Exists(python) || !File.Exists(server))
                        throw new FileNotFoundException("실행 파일이 누락되었습니다. 다운로드 EXE로 --repair를 실행하세요.");
                    // Reserve app lifetime before releasing maintenance so a
                    // native Windows Settings uninstaller cannot overtake startup.
                    lifetime = new Mutex(false, ProductConfig.AppMutex);
                }
                child = new Process();
                child.StartInfo = new ProcessStartInfo(python) {
                    Arguments = String.Join(" ", new[] { "-B", "-X", "utf8", server }.Concat(options.Values).Select(Quote)),
                    WorkingDirectory = root,
                    UseShellExecute = false,
                    CreateNoWindow = true,
                    RedirectStandardOutput = options.Diagnostic,
                    RedirectStandardError = options.Diagnostic
                };
                ConfigureRuntimeHandoff(child.StartInfo, options.Diagnostic);
                if (options.Diagnostic)
                    ConfigureDiagnosticOutput(child, delegate(string text, bool error) { WriteConsole(text, error); });
                if (!child.Start()) throw new InvalidOperationException("로컬 서버를 시작할 수 없습니다.");
                if (options.Diagnostic) { child.BeginOutputReadLine(); child.BeginErrorReadLine(); }
                gate.ReleaseMutex();
                acquired = false;
                // Normal startup is acknowledged by the runtime only after it
                // can serve requests and has opened/restored the requested UI.
                // Diagnostics instead acknowledge this handoff and wait for the
                // child below; the public launcher propagates its actual result.
                if (options.Diagnostic) SignalStartup();
                // This stub remains alive, keeping the app mutex visible even
                // for noncanonical --data-dir paths until the server has exited.
                child.WaitForExit();
                return child.ExitCode;
            }
            finally
            {
                if (acquired) gate.ReleaseMutex();
                if (child != null) child.Dispose();
                if (lifetime != null) lifetime.Dispose();
            }
        }
    }

    [STAThread]
    private static int Main(string[] args)
    {
        bool diagnostic = args.Contains("--version") || args.Contains("--smoke-test");
        bool startedByDownload = false;
        try
        {
            startedByDownload = ValidatedStartupEventName() != null;
            Arguments options = ParseArguments(args);
            if (IsElevated())
            {
                const string message = "이 프로그램은 현재 사용자용입니다. 관리자 권한으로 실행을 해제하고 일반 사용자 권한으로 다시 실행하세요.";
                if (diagnostic) WriteConsole(message, true);
                if (!startedByDownload && !diagnostic)
                    MessageBox.Show(message, ProductConfig.ProductName, MessageBoxButtons.OK, MessageBoxIcon.Warning);
                return 10;
            }
            return Run(options);
        }
        catch (Exception ex)
        {
            string message;
            int code;
            if (ex is ArgumentException) { message = ex.Message; code = 2; }
            else if (ex is InvalidDataException) { message = ex.Message; code = 3; }
            else if (ex is MaintenanceBusyException) { message = ex.Message; code = 6; }
            else if (ex is TimeoutException) { message = ex.Message; code = 6; }
            else
            {
                message = "로컬 서버를 시작할 수 없습니다. 실행 중인 작업을 종료한 뒤 다운로드 EXE로 --repair를 실행하세요.";
                code = 9;
            }
            if (diagnostic) WriteConsole(message, true);
            if (!startedByDownload && !diagnostic && !(ex is MaintenanceBusyException))
                MessageBox.Show(message, ProductConfig.ProductName, MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return code;
        }
    }
}
