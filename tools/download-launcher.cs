// Public single-EXE entry point: a fixed per-user installation with an embedded,
// offline setup. Application arguments are accepted only after the -- delimiter.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Win32;

internal static class DownloadLauncher
{
    internal enum Request { Automatic, Install, Repair, Uninstall, Help }
    internal enum InstallationKind { Missing, Complete, Incomplete, Unknown }
    internal enum ActionKind { Install, Repair, Launch, Nothing, Uninstall, BlockUnknown, BlockNewer }

    internal sealed class Options
    {
        internal Request Request = Request.Automatic;
        internal bool Silent;
        internal bool NoLaunch;
        internal string[] AppArguments = new string[0];
    }

    internal sealed class Registration
    {
        internal readonly bool Present;
        internal readonly bool Readable;
        internal readonly string DisplayVersion;
        internal Registration(bool present, bool readable, string displayVersion)
        {
            Present = present; Readable = readable; DisplayVersion = displayVersion;
        }
    }

    internal sealed class Installation
    {
        internal readonly InstallationKind Kind;
        internal readonly Version Version;
        internal readonly string Reason;
        internal Installation(InstallationKind kind, Version version, string reason)
        {
            Kind = kind; Version = version; Reason = reason;
        }
    }

    private sealed class Manifest
    {
        internal Version Version;
        internal Dictionary<string, string> Hashes;
        internal bool ForeignProduct;
        internal string Error;
    }

    internal sealed class LauncherFailure : Exception
    {
        internal readonly int Code;
        internal LauncherFailure(int code, string message) : base(message) { Code = code; }
    }

    // These diagnostics contain fixed stage names, validated versions and error
    // codes only. In particular, never write argv, exception messages, URLs or
    // user data. Every operation is best effort and cannot alter launcher policy.
    private sealed class DiagnosticLog
    {
        private const int MaximumTraceBytes = 64 * 1024;
        private const int MaximumSetupBytes = 4 * 1024 * 1024;
        private readonly string directory;
        private readonly string tracePath;
        internal readonly string SetupPath;

        private DiagnosticLog(string directory)
        {
            this.directory = directory;
            string suffix = DateTime.UtcNow.ToString("yyyyMMdd'T'HHmmssfff'Z'", CultureInfo.InvariantCulture) +
                "-" + Guid.NewGuid().ToString("N") + ".log";
            tracePath = Path.Combine(directory, "download-launcher-" + suffix);
            SetupPath = Path.Combine(directory, "download-setup-" + suffix);
            using (var file = new FileStream(tracePath, FileMode.CreateNew, FileAccess.Write, FileShare.Read)) { }
            Prune(directory, "download-launcher-");
        }

        internal static DiagnosticLog Create(string dataDirectory)
        {
            try
            {
                string directory = Path.Combine(dataDirectory, "logs");
                AppLauncher.EnsureNoReparsePoints(directory);
                Directory.CreateDirectory(directory);
                AppLauncher.EnsureNoReparsePoints(directory);
                return new DiagnosticLog(directory);
            }
            catch { return null; }
        }

        private static void Prune(string directory, string prefix)
        {
            try
            {
                string pattern = "^" + Regex.Escape(prefix) + @"[0-9]{8}T[0-9]{9}Z-[0-9a-f]{32}\.log$";
                foreach (string path in Directory.GetFiles(directory, prefix + "*.log")
                    .Where(path => Regex.IsMatch(Path.GetFileName(path), pattern))
                    .OrderByDescending(path => Path.GetFileName(path), StringComparer.Ordinal).Skip(8))
                {
                    try
                    {
                        AppLauncher.EnsureNoReparsePoints(path);
                        File.Delete(path);
                    }
                    catch { }
                }
            }
            catch { }
        }

        internal void Write(string value)
        {
            try
            {
                AppLauncher.EnsureNoReparsePoints(tracePath);
                string line = DateTime.UtcNow.ToString("o", CultureInfo.InvariantCulture) + " " + value + Environment.NewLine;
                if (line.Length > 2048 || new FileInfo(tracePath).Length + Encoding.UTF8.GetByteCount(line) > MaximumTraceBytes) return;
                File.AppendAllText(tracePath, line, new UTF8Encoding(false));
            }
            catch { }
        }

        internal string PrepareSetupLog()
        {
            try
            {
                AppLauncher.EnsureNoReparsePoints(SetupPath);
                using (var probe = new FileStream(SetupPath, FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.Read)) { }
                Prune(directory, "download-setup-");
                return SetupPath;
            }
            catch
            {
                Write("setup.log.disabled");
                return null;
            }
        }

        // Invoke only after setup has exited. Keep its final diagnostic tail if a
        // future large payload would otherwise produce an oversized native log.
        internal void BoundSetupLog()
        {
            try
            {
                AppLauncher.EnsureNoReparsePoints(SetupPath);
                if (!File.Exists(SetupPath) || new FileInfo(SetupPath).Length <= MaximumSetupBytes) return;
                byte[] tail = new byte[MaximumSetupBytes];
                int read = 0;
                using (var input = new FileStream(SetupPath, FileMode.Open, FileAccess.Read, FileShare.Read))
                {
                    input.Seek(-MaximumSetupBytes, SeekOrigin.End);
                    while (read < tail.Length)
                    {
                        int count = input.Read(tail, read, tail.Length - read);
                        if (count == 0) break;
                        read += count;
                    }
                }
                using (var output = new FileStream(SetupPath, FileMode.Create, FileAccess.Write, FileShare.Read))
                    output.Write(tail, 0, read);
                Write("setup.log.tail_retained");
            }
            catch { }
        }
    }

    private static DiagnosticLog diagnostic;

    private static void Trace(string stage)
    {
        if (diagnostic != null) diagnostic.Write(stage);
    }

    private static void TraceInstallation(string stage, Installation installation)
    {
        // Inspection reasons originate from fixed launcher strings, not OS
        // exception messages or manifest-provided content.
        Trace(stage + " kind=" + installation.Kind + " version=" +
            (installation.Version == null ? "unknown" : installation.Version.ToString()) +
            " reason=" + (installation.Reason ?? "").Replace('\r', ' ').Replace('\n', ' '));
    }

    private static int Completed(int code)
    {
        Trace("complete exit=" + code.ToString(CultureInfo.InvariantCulture));
        return code;
    }

    private static void TraceFailure(Exception error, int code)
    {
        try
        {
            string value = "error exit=" + code.ToString(CultureInfo.InvariantCulture) +
                " type=" + error.GetType().FullName +
                " hresult=0x" + unchecked((uint)Marshal.GetHRForException(error)).ToString("X8", CultureInfo.InvariantCulture);
            var native = error as System.ComponentModel.Win32Exception;
            if (native != null) value += " win32=" + native.NativeErrorCode.ToString(CultureInfo.InvariantCulture);
            Trace(value);
        }
        catch { }
    }

    private const int MaxManifestBytes = 16 * 1024 * 1024;
    private const int MaxManifestFiles = 50000;
    private const string ManifestName = "install-manifest.json";
    private const string InstallingMarker = "INSTALLING.txt";

    internal static Version ParseVersion(string value)
    {
        if (value == null || value.Length > 64)
            throw new InvalidDataException("버전 정보를 읽을 수 없습니다.");
        string[] pieces = value.Trim().Split('.');
        int[] numbers = new int[3];
        if (pieces.Length != 3) throw new InvalidDataException("버전 정보는 숫자 세 부분이어야 합니다.");
        for (int i = 0; i < pieces.Length; i++)
        {
            if (pieces[i].Length == 0 || pieces[i].Any(ch => ch < '0' || ch > '9') ||
                !Int32.TryParse(pieces[i], NumberStyles.None, CultureInfo.InvariantCulture, out numbers[i]) ||
                numbers[i] > 65535)
                throw new InvalidDataException("버전 정보가 올바르지 않습니다.");
        }
        return new Version(numbers[0], numbers[1], numbers[2]);
    }

    internal static Options ParseOptions(string[] args)
    {
        if (args == null) throw new ArgumentException("실행 인수가 올바르지 않습니다.");
        var options = new Options();
        var seen = new HashSet<string>(StringComparer.Ordinal);
        bool delimiter = false;
        for (int i = 0; i < args.Length; i++)
        {
            string arg = args[i];
            if (arg == "--")
            {
                delimiter = true;
                options.AppArguments = AppLauncher.ParsePublicArguments(args.Skip(i + 1).ToArray()).Values;
                break;
            }
            if (arg == null || !seen.Add(arg)) throw new ArgumentException("같은 옵션을 두 번 지정할 수 없습니다.");
            if (arg == "--silent") options.Silent = true;
            else if (arg == "--no-launch") options.NoLaunch = true;
            else
            {
                Request request;
                if (arg == "--install") request = Request.Install;
                else if (arg == "--repair") request = Request.Repair;
                else if (arg == "--uninstall") request = Request.Uninstall;
                else if (arg == "--help") request = Request.Help;
                else throw new ArgumentException("지원하지 않는 옵션입니다. --help를 확인하세요. 앱 옵션 앞에는 --를 넣으세요.");
                if (options.Request != Request.Automatic)
                    throw new ArgumentException("--install, --repair, --uninstall, --help 중 하나만 지정하세요.");
                options.Request = request;
            }
        }
        if (options.Request == Request.Help && (args.Length != 1 || delimiter))
            throw new ArgumentException("--help는 다른 옵션과 함께 사용할 수 없습니다.");
        if (options.Silent && options.Request != Request.Install && options.Request != Request.Repair && options.Request != Request.Uninstall)
            throw new ArgumentException("--silent는 --install, --repair 또는 --uninstall과 함께 사용하세요.");
        if (options.NoLaunch && options.Request != Request.Install && options.Request != Request.Repair)
            throw new ArgumentException("--no-launch는 --install 또는 --repair와 함께 사용하세요.");
        if (delimiter && (options.Request == Request.Uninstall || options.Request == Request.Help))
            throw new ArgumentException("제거 또는 도움말 요청에는 앱 옵션을 지정할 수 없습니다.");
        if (options.NoLaunch && options.AppArguments.Length != 0)
            throw new ArgumentException("--no-launch와 앱 실행 옵션을 함께 지정할 수 없습니다.");
        if (!delimiter && !options.NoLaunch && options.Request != Request.Help && options.Request != Request.Uninstall)
            options.AppArguments = AppLauncher.ParsePublicArguments(new string[0]).Values;
        return options;
    }

    internal static ActionKind Decide(Version bundled, Installation installed, Options options)
    {
        if (options.Request == Request.Help) return ActionKind.Nothing;
        if (options.Request == Request.Uninstall) return ActionKind.Uninstall;
        if (installed.Kind == InstallationKind.Unknown ||
            (installed.Kind != InstallationKind.Missing && installed.Version == null))
            return ActionKind.BlockUnknown;
        if (installed.Kind == InstallationKind.Missing) return ActionKind.Install;
        if (installed.Kind == InstallationKind.Incomplete)
            return installed.Version > bundled ? ActionKind.BlockNewer : ActionKind.Repair;
        if (options.Request == Request.Repair)
            return installed.Version > bundled ? ActionKind.BlockNewer : ActionKind.Repair;
        if (installed.Version < bundled) return ActionKind.Install;
        return options.NoLaunch ? ActionKind.Nothing : ActionKind.Launch;
    }

    private static Version Highest(params Version[] versions)
    {
        Version result = null;
        foreach (Version version in versions)
            if (version != null && (result == null || version > result)) result = version;
        return result;
    }

    private static bool Attributes(string path, out FileAttributes attributes)
    {
        try { attributes = File.GetAttributes(path); return true; }
        catch (FileNotFoundException) { attributes = 0; return false; }
        catch (DirectoryNotFoundException) { attributes = 0; return false; }
    }

    private static string ReadBoundedText(string path, int maximum)
    {
        AppLauncher.EnsureNoReparsePoints(path);
        FileAttributes attributes;
        if (!Attributes(path, out attributes)) throw new FileNotFoundException();
        if ((attributes & FileAttributes.Directory) != 0)
            throw new InvalidDataException("설치 정보 파일이 폴더로 바뀌었습니다.");
        // Check both FileInfo and the locked stream: neither an oversized file
        // nor a concurrent writer can cause an unbounded allocation.
        if (new FileInfo(path).Length > maximum) throw new InvalidDataException("설치 정보 파일이 너무 큽니다.");
        using (var input = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read))
        {
            if (input.Length > maximum) throw new InvalidDataException("설치 정보 파일이 너무 큽니다.");
            using (var reader = new StreamReader(input, System.Text.Encoding.UTF8, true)) return reader.ReadToEnd();
        }
    }

    private static Version ReadMarker(string root, string name)
    {
        string path = Path.Combine(root, name);
        FileAttributes attributes;
        if (!Attributes(path, out attributes)) return null;
        return ParseVersion(ReadBoundedText(path, 64));
    }

    private static string JsonString(Dictionary<string, object> value, string key)
    {
        object result;
        return value.TryGetValue(key, out result) ? result as string : null;
    }

    private static string ManifestPath(string path)
    {
        if (String.IsNullOrEmpty(path) || path.Length > 1024 || Path.IsPathRooted(path) || path.IndexOf(':') >= 0)
            throw new InvalidDataException("설치 파일 경로가 올바르지 않습니다.");
        string normalized = path.Replace('\\', '/');
        string[] parts = normalized.Split('/');
        foreach (string part in parts)
        {
            if (part.Length == 0 || part == "." || part == ".." || part.EndsWith(".", StringComparison.Ordinal) ||
                part.EndsWith(" ", StringComparison.Ordinal) ||
                part.Any(ch => ch < 32 || "<>:\"|?*".IndexOf(ch) >= 0))
                throw new InvalidDataException("설치 파일 경로가 올바르지 않습니다.");
            string device = part.Split('.')[0].ToUpperInvariant();
            if (device == "CON" || device == "PRN" || device == "AUX" || device == "NUL" ||
                (device.Length == 4 && (device.StartsWith("COM", StringComparison.Ordinal) ||
                 device.StartsWith("LPT", StringComparison.Ordinal)) && device[3] >= '1' && device[3] <= '9'))
                throw new InvalidDataException("예약된 Windows 파일 이름은 사용할 수 없습니다.");
        }
        if (String.Equals(normalized, ManifestName, StringComparison.OrdinalIgnoreCase) ||
            String.Equals(normalized, InstallingMarker, StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("설치 관리 파일을 페이로드 목록에 포함할 수 없습니다.");
        return normalized;
    }

    private static Manifest ReadManifest(string root)
    {
        string path = Path.Combine(root, ManifestName);
        FileAttributes attributes;
        if (!Attributes(path, out attributes)) return null;
        var manifest = new Manifest();
        try
        {
            var serializer = new JavaScriptSerializer { MaxJsonLength = MaxManifestBytes, RecursionLimit = 16 };
            var document = serializer.DeserializeObject(ReadBoundedText(path, MaxManifestBytes)) as Dictionary<string, object>;
            if (document == null) throw new InvalidDataException("설치 파일 목록 형식이 올바르지 않습니다.");
            string product = JsonString(document, "productId");
            if (product != ProductConfig.ProductId)
            {
                manifest.ForeignProduct = product != null;
                throw new InvalidDataException("설치 파일 목록의 제품 정보가 일치하지 않습니다.");
            }
            manifest.Version = ParseVersion(JsonString(document, "version"));
            object raw;
            object[] entries = document.TryGetValue("files", out raw) ? raw as object[] : null;
            if (entries == null || entries.Length == 0 || entries.Length > MaxManifestFiles)
                throw new InvalidDataException("설치 파일 목록이 비어 있거나 너무 큽니다.");
            var hashes = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
            foreach (object item in entries)
            {
                var file = item as Dictionary<string, object>;
                if (file == null) throw new InvalidDataException("설치 파일 목록 항목이 올바르지 않습니다.");
                string relative = ManifestPath(JsonString(file, "path"));
                string hash = JsonString(file, "sha256");
                if (hash == null || hash.Length != 64 ||
                    hash.Any(ch => !(ch >= '0' && ch <= '9') && !(ch >= 'a' && ch <= 'f') && !(ch >= 'A' && ch <= 'F')))
                    throw new InvalidDataException("설치 파일 해시가 올바르지 않습니다.");
                if (hashes.ContainsKey(relative)) throw new InvalidDataException("설치 파일 목록에 중복 경로가 있습니다.");
                hashes.Add(relative, hash);
            }
            foreach (string required in new[] {
                ProductConfig.ApplicationExe, "runtime/pythonw.exe", "runtime/python.exe", "runtime/python314.dll",
                "runtime/python314.zip", "server.py", "static/index.html", "product.json", "VERSION.txt"
            })
                if (!hashes.ContainsKey(required)) throw new InvalidDataException("필수 설치 파일이 목록에서 누락되었습니다.");
            manifest.Hashes = hashes;
        }
        catch (InvalidDataException ex) { manifest.Error = ex.Message; }
        catch (ArgumentException) { manifest.Error = "설치 파일 목록을 해석할 수 없습니다."; }
        catch (InvalidOperationException) { manifest.Error = "설치 파일 목록을 해석할 수 없습니다."; }
        return manifest;
    }

    private static bool InstallerOwned(string relative)
    {
        return String.Equals(relative, ManifestName, StringComparison.OrdinalIgnoreCase) ||
               String.Equals(relative, InstallingMarker, StringComparison.OrdinalIgnoreCase) ||
               String.Equals(relative, "unins000.exe", StringComparison.OrdinalIgnoreCase) ||
               String.Equals(relative, "unins000.dat", StringComparison.OrdinalIgnoreCase) ||
               String.Equals(relative, "unins000.msg", StringComparison.OrdinalIgnoreCase);
    }

    private static bool RequiredUninstallFilesAvailable(string root)
    {
        foreach (string name in new[] { "unins000.exe", "unins000.dat" })
        {
            string path = Path.Combine(root, name);
            AppLauncher.EnsureNoReparsePoints(path);
            FileAttributes attributes;
            if (!Attributes(path, out attributes) || (attributes & FileAttributes.Directory) != 0 || new FileInfo(path).Length == 0)
                return false;
        }
        return true;
    }

    internal static bool UninstallReady(string root, Registration registration)
    {
        AppLauncher.EnsureNoReparsePoints(root);
        FileAttributes attributes;
        bool exists = Attributes(root, out attributes);
        if (registration == null || !registration.Readable)
            throw new InvalidDataException("설치 등록 정보를 읽을 수 없습니다. --repair로 설치 상태를 먼저 복구하세요.");
        if (!exists && !registration.Present) return false;
        if (!exists || (attributes & FileAttributes.Directory) == 0 || !RequiredUninstallFilesAvailable(root))
            throw new InvalidDataException("기존 설치의 제거 파일이 불완전합니다. 같은 버전 이상의 다운로드 EXE로 --repair를 실행한 뒤 제거하세요.");
        return true;
    }

    private static IEnumerable<string> TreeFiles(string root)
    {
        var directories = new Stack<string>();
        directories.Push(root);
        while (directories.Count != 0)
        {
            string directory = directories.Pop();
            AppLauncher.EnsureNoReparsePoints(directory);
            foreach (string path in Directory.GetFileSystemEntries(directory))
            {
                AppLauncher.EnsureNoReparsePoints(path);
                FileAttributes attributes = File.GetAttributes(path);
                if ((attributes & FileAttributes.Directory) != 0) directories.Push(path);
                else yield return path;
            }
        }
    }

    private static void VerifyInventory(string root, Manifest manifest)
    {
        string prefix = Path.GetFullPath(root).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar) + Path.DirectorySeparatorChar;
        foreach (KeyValuePair<string, string> item in manifest.Hashes)
        {
            string path = Path.GetFullPath(Path.Combine(root, item.Key.Replace('/', Path.DirectorySeparatorChar)));
            if (!path.StartsWith(prefix, StringComparison.OrdinalIgnoreCase)) throw new InvalidDataException("설치 경로를 벗어나는 파일입니다.");
            AppLauncher.EnsureNoReparsePoints(path);
            FileAttributes attributes;
            if (!Attributes(path, out attributes) || (attributes & FileAttributes.Directory) != 0)
                throw new InvalidDataException("설치 파일이 누락되었습니다.");
            using (var input = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read))
            using (SHA256 sha = SHA256.Create())
            {
                string actual = BitConverter.ToString(sha.ComputeHash(input)).Replace("-", "");
                if (!String.Equals(actual, item.Value, StringComparison.OrdinalIgnoreCase))
                    throw new InvalidDataException("설치 파일이 변경되었거나 손상되었습니다.");
            }
        }
        // Stale modules and other unlisted files can change Python's behavior;
        // validating only a short sentinel list would miss an incomplete update.
        foreach (string path in TreeFiles(root))
        {
            string relative = Path.GetFullPath(path).Substring(prefix.Length).Replace(Path.DirectorySeparatorChar, '/');
            if (!manifest.Hashes.ContainsKey(relative) && !InstallerOwned(relative))
                throw new InvalidDataException("설치 파일 목록에 없는 파일이 있습니다.");
        }
    }

    internal static Installation InspectInstallation(string root, Registration registration)
    {
        try
        {
            Trace("inspect.registration present=" + (registration != null && registration.Present) +
                " readable=" + (registration != null && registration.Readable));
            AppLauncher.EnsureNoReparsePoints(root);
            if (registration == null || !registration.Readable)
                return new Installation(InstallationKind.Unknown, null, "설치 등록 정보를 읽을 수 없습니다.");
            Version registered = registration.Present ? ParseVersion(registration.DisplayVersion) : null;
            FileAttributes attributes;
            bool exists = Attributes(root, out attributes);
            if (!exists)
                return registered == null
                    ? new Installation(InstallationKind.Missing, null, "")
                    : new Installation(InstallationKind.Incomplete, registered, "등록된 설치 폴더가 없습니다.");
            if ((attributes & FileAttributes.Directory) == 0)
                return new Installation(InstallationKind.Unknown, registered, "설치 경로가 폴더가 아닙니다.");
            Version marker = ReadMarker(root, "VERSION.txt");
            Version installing = ReadMarker(root, InstallingMarker);
            Manifest manifest = ReadManifest(root);
            Trace("inspect.versions registered=" + (registered == null ? "missing" : registered.ToString()) +
                " marker=" + (marker == null ? "missing" : marker.ToString()) +
                " pending=" + (installing == null ? "missing" : installing.ToString()) +
                " manifest=" + (manifest == null || manifest.Version == null ? "missing" : manifest.Version.ToString()));
            if (manifest != null && manifest.Error != null) Trace("inspect.manifest.invalid reason=" + manifest.Error);
            Version known = Highest(registered, marker, installing, manifest == null ? null : manifest.Version);
            if (known == null || (manifest != null && manifest.ForeignProduct))
                return new Installation(InstallationKind.Unknown, known, "기존 설치의 제품과 버전을 확인할 수 없습니다.");
            // Inspect the existing tree even if the manifest is damaged, so a
            // repair can never follow a junction or symlink outside this root.
            foreach (string ignored in TreeFiles(root)) { }
            if (installing != null)
                return new Installation(InstallationKind.Incomplete, known, "이전 설치가 완료되지 않았습니다.");
            if (!registration.Present || !RequiredUninstallFilesAvailable(root))
                return new Installation(InstallationKind.Incomplete, known, "현재 사용자용 설치 등록 또는 제거 파일이 누락되었습니다.");
            if (marker == null || manifest == null || manifest.Hashes == null || manifest.Error != null)
                return new Installation(InstallationKind.Incomplete, known, "설치 정보 또는 파일 목록이 불완전합니다.");
            if (manifest.Version != marker || (registered != null && registered != marker))
                return new Installation(InstallationKind.Incomplete, known, "설치 버전 정보가 서로 일치하지 않습니다.");
            try { VerifyInventory(root, manifest); }
            catch (InvalidDataException ex) { return new Installation(InstallationKind.Incomplete, known, ex.Message); }
            return new Installation(InstallationKind.Complete, known, "");
        }
        catch (InvalidDataException ex) { return new Installation(InstallationKind.Unknown, null, ex.Message); }
        catch (IOException ex) { TraceFailure(ex, 3); return new Installation(InstallationKind.Unknown, null, "설치 파일을 안전하게 읽을 수 없습니다."); }
        catch (UnauthorizedAccessException ex) { TraceFailure(ex, 3); return new Installation(InstallationKind.Unknown, null, "설치 폴더에 접근할 수 없습니다."); }
        catch (SecurityException ex) { TraceFailure(ex, 3); return new Installation(InstallationKind.Unknown, null, "설치 폴더의 권한을 확인할 수 없습니다."); }
    }

    private static Registration ReadRegistration()
    {
        try
        {
            using (RegistryKey key = Registry.CurrentUser.OpenSubKey(
                @"Software\Microsoft\Windows\CurrentVersion\Uninstall\" + ProductConfig.AppId + "_is1", false))
            {
                if (key == null) return new Registration(false, true, null);
                return new Registration(true, true, key.GetValue("DisplayVersion", null, RegistryValueOptions.DoNotExpandEnvironmentNames) as string);
            }
        }
        catch (IOException ex) { TraceFailure(ex, 3); return new Registration(true, false, null); }
        catch (UnauthorizedAccessException ex) { TraceFailure(ex, 3); return new Registration(true, false, null); }
        catch (SecurityException ex) { TraceFailure(ex, 3); return new Registration(true, false, null); }
    }

    internal static bool IsApplicationBusy(string dataDirectory, string mutexName)
    {
        try
        {
            try { using (Mutex active = Mutex.OpenExisting(mutexName)) return true; }
            catch (WaitHandleCannotBeOpenedException) { }
            string path = Path.Combine(dataDirectory, "instance.lock");
            AppLauncher.EnsureNoReparsePoints(path);
            FileAttributes attributes;
            if (!Attributes(path, out attributes)) return false;
            if ((attributes & FileAttributes.Directory) != 0) return true;
            using (var file = new FileStream(path, FileMode.Open, FileAccess.ReadWrite, FileShare.ReadWrite))
            {
                file.Lock(0, 1);
                try { return false; }
                finally { file.Unlock(0, 1); }
            }
        }
        catch (FileNotFoundException) { return false; }
        catch (DirectoryNotFoundException) { return false; }
        catch (IOException) { return true; }
        catch (UnauthorizedAccessException) { return true; }
        catch (SecurityException) { return true; }
    }

    private static void RequireStopped(string dataDirectory)
    {
        try { AppLauncher.EnsureNoReparsePoints(dataDirectory); }
        catch (AppLauncher.UnsafePathException)
        {
            throw new LauncherFailure(3, "데이터 경로에 연결된 폴더가 있어 기존 파일을 보존하고 작업을 중단했습니다.");
        }
        if (IsApplicationBusy(dataDirectory, ProductConfig.AppMutex))
            throw new LauncherFailure(5, "프로그램 또는 기존 로컬 웹 작업이 실행 중입니다. 브라우저의 종료 기능으로 작업을 정상 종료한 뒤 다시 시도하세요. 실행 중인 작업은 강제로 종료하지 않습니다.");
    }

    internal static string Quote(string value) { return AppLauncher.Quote(value); }

    // The caller must release the download gate before entering this method.
    // Diagnostic invocations are command-line operations: their real completion,
    // streams and exit status must reach the caller. GUI launches detach only
    // after the runtime reports readiness, not merely after its process starts.
    internal static int WaitForApplication(Process process, WaitHandle ready, bool diagnostic)
    {
        Trace("app.ready.wait");
        Stopwatch elapsed = Stopwatch.StartNew();
        while (!ready.WaitOne(100))
        {
            if (process.HasExited)
            {
                process.WaitForExit();
                // A reused instance can acknowledge and exit between the first
                // wait timing out and HasExited becoming true. Re-read the
                // manual-reset event after exit before rejecting that launch.
                if (!diagnostic && process.ExitCode == 0 && ready.WaitOne(0))
                {
                    Trace("app.ready.received_after_exit");
                    return 0;
                }
                Trace("app.exited_before_ready exit=" + process.ExitCode.ToString(CultureInfo.InvariantCulture));
                if (diagnostic) return process.ExitCode;
                throw new LauncherFailure(9, "설치된 앱의 시작을 확인하지 못했습니다. 실행 중인 작업을 확인한 뒤 다시 시도하세요.");
            }
            if (elapsed.Elapsed > TimeSpan.FromSeconds(60))
            {
                Trace("app.ready.timeout");
                throw new LauncherFailure(9, "설치된 앱의 시작을 확인하지 못했습니다. 실행 중인 작업을 확인한 뒤 다시 시도하세요.");
            }
        }
        Trace("app.ready.received");
        if (!diagnostic)
        {
            if (process.HasExited && process.ExitCode != 0)
            {
                Trace("app.exited_at_ready exit=" + process.ExitCode.ToString(CultureInfo.InvariantCulture));
                throw new LauncherFailure(9, "설치된 앱의 시작을 확인하지 못했습니다. 실행 중인 작업을 확인한 뒤 다시 시도하세요.");
            }
            return 0;
        }
        Trace("app.diagnostic.wait");
        process.WaitForExit(); // Also drains asynchronous stdout/stderr callbacks.
        Trace("app.diagnostic.exit=" + process.ExitCode.ToString(CultureInfo.InvariantCulture));
        return process.ExitCode;
    }

    private static int LaunchInstalled(string root, string[] args, Mutex gate, ref bool gateAcquired,
        AppLauncher.MaintenanceGuard maintenance)
    {
        string exe = Path.Combine(root, ProductConfig.ApplicationExe);
        AppLauncher.EnsureNoReparsePoints(exe);
        if (String.Equals(Path.GetFullPath(exe), Path.GetFullPath(Assembly.GetExecutingAssembly().Location), StringComparison.OrdinalIgnoreCase))
            throw new LauncherFailure(9, "다운로드 EXE를 설치 폴더의 앱 실행 파일에 덮어쓰지 마세요.");
        try
        {
            Trace("app.start.prepare");
            string readyName = AppLauncher.NewStartupEventName();
            bool diagnostic = args.Contains("--version") || args.Contains("--smoke-test");
            bool created;
            using (var ready = new EventWaitHandle(false, EventResetMode.ManualReset, readyName, out created))
            using (var starting = new Mutex(false, ProductConfig.AppMutex))
            {
                if (!created) throw new InvalidOperationException();
                // This reservation is created while maintenance is owned. Native
                // uninstall must now see an app handle when it acquires the guard.
                maintenance.Dispose();
                Trace("maintenance.released_for_app");
                var start = new ProcessStartInfo(exe) {
                    Arguments = String.Join(" ", args.Select(Quote)), WorkingDirectory = root,
                    UseShellExecute = false, CreateNoWindow = diagnostic
                };
                start.EnvironmentVariables[AppLauncher.StartupEventVariable] = readyName;
                using (var process = new Process())
                {
                    process.StartInfo = start;
                    if (diagnostic)
                        AppLauncher.ConfigureDiagnosticOutput(process, delegate(string text, bool error) {
                            AppLauncher.WriteConsole(text, error);
                        });
                    if (!process.Start()) throw new InvalidOperationException();
                    Trace("app.process.started pid=" + process.Id.ToString(CultureInfo.InvariantCulture));
                    if (diagnostic) { process.BeginOutputReadLine(); process.BeginErrorReadLine(); }
                    // The installed stub takes this same gate. Release it before
                    // waiting for startup, while a temporary app handle prevents
                    // another maintenance operation from overtaking this launch.
                    gate.ReleaseMutex();
                    gateAcquired = false;
                    Trace("download.released_for_app");
                    return WaitForApplication(process, ready, diagnostic);
                }
            }
        }
        catch (Exception ex)
        {
            if (ex is LauncherFailure) throw;
            TraceFailure(ex, 9);
            throw new LauncherFailure(9, "설치된 앱을 시작할 수 없습니다. 다운로드 EXE로 --repair를 실행하세요.");
        }
    }

    private static int RunSetup()
    {
        // Main rejects elevated tokens before this point. No administrator
        // process ever executes a payload extracted to a user-writable parent.
        string parent = Path.GetTempPath();
        Trace("setup.temp.inspect");
        AppLauncher.EnsureNoReparsePoints(parent);
        string directory = Path.Combine(parent, ProductConfig.ProductId + "-setup-" + Guid.NewGuid().ToString("N"));
        Trace("setup.temp.create");
        Directory.CreateDirectory(directory);
        Trace("setup.temp.created");
        string setup = Path.Combine(directory, "Product-Setup.exe");
        try
        {
            AppLauncher.EnsureNoReparsePoints(directory);
            byte[] expected;
            Trace("setup.resource.extract");
            using (Stream resource = Assembly.GetExecutingAssembly().GetManifestResourceStream("Product.Setup"))
            {
                if (resource == null) throw new LauncherFailure(7, "다운로드 EXE에 내장 설치 파일이 없습니다. 공식 릴리스 파일을 다시 받으세요.");
                using (SHA256 sha = SHA256.Create()) expected = sha.ComputeHash(resource);
                resource.Position = 0;
                using (var output = new FileStream(setup, FileMode.CreateNew, FileAccess.Write, FileShare.None)) resource.CopyTo(output);
            }
            using (var locked = new FileStream(setup, FileMode.Open, FileAccess.Read, FileShare.Read))
            {
                Trace("setup.resource.verify");
                using (SHA256 sha = SHA256.Create())
                    if (!expected.SequenceEqual(sha.ComputeHash(locked)))
                        throw new LauncherFailure(7, "내장 설치 파일 검증에 실패했습니다. 공식 릴리스 파일을 다시 받으세요.");
                string setupArguments = "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /SP-";
                string setupLog = DownloadLauncher.diagnostic == null ? null : DownloadLauncher.diagnostic.PrepareSetupLog();
                if (setupLog != null)
                {
                    setupArguments += " " + Quote("/LOG=" + setupLog);
                    Trace("setup.log.enabled");
                }
                Trace("setup.process.start");
                using (Process process = Process.Start(new ProcessStartInfo(setup) {
                    Arguments = setupArguments,
                    WorkingDirectory = directory, UseShellExecute = false
                }))
                {
                    if (process == null) throw new LauncherFailure(7, "설치 프로그램을 시작할 수 없습니다.");
                    Trace("setup.process.started pid=" + process.Id.ToString(CultureInfo.InvariantCulture));
                    Trace("setup.process.wait");
                    process.WaitForExit();
                    Trace("setup.process.exit=" + process.ExitCode.ToString(CultureInfo.InvariantCulture));
                    if (DownloadLauncher.diagnostic != null) DownloadLauncher.diagnostic.BoundSetupLog();
                    if (process.ExitCode != 0)
                        throw new LauncherFailure(7, "설치를 완료하지 못했습니다. 실행 중인 앱을 종료하고 다시 시도하세요. 설치 종료 코드: " + process.ExitCode);
                }
            }
            return 0;
        }
        finally
        {
            Trace("setup.temp.cleanup");
            try { File.Delete(setup); Directory.Delete(directory, false); }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
        }
    }

    private static int Uninstall(string root, string dataDirectory, bool silent, AppLauncher.MaintenanceGuard maintenance)
    {
        Trace("uninstall.preflight");
        try { if (!UninstallReady(root, ReadRegistration())) return 0; }
        catch (InvalidDataException ex) { throw new LauncherFailure(3, ex.Message); }
        string uninstaller = Path.Combine(root, "unins000.exe");
        RequireStopped(dataDirectory);
        AppLauncher.EnsureNoReparsePoints(uninstaller);
        foreach (string ignored in TreeFiles(root)) { }
        maintenance.Dispose(); // Inner uninstaller owns the same guard for its lifetime.
        Trace("maintenance.released_for_uninstall");
        Trace("uninstall.process.start");
        using (Process process = Process.Start(new ProcessStartInfo(uninstaller) {
            Arguments = silent ? "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART" : "/NORESTART",
            WorkingDirectory = Environment.SystemDirectory, UseShellExecute = false
        }))
        {
            if (process == null) throw new LauncherFailure(7, "설치 제거 프로그램을 시작할 수 없습니다.");
            Trace("uninstall.process.started pid=" + process.Id.ToString(CultureInfo.InvariantCulture));
            process.WaitForExit();
            Trace("uninstall.process.exit=" + process.ExitCode.ToString(CultureInfo.InvariantCulture));
            if (process.ExitCode != 0) throw new LauncherFailure(7, "설치 제거를 완료하지 못했습니다. 종료 코드: " + process.ExitCode);
        }
        Stopwatch cleanup = Stopwatch.StartNew();
        while (Directory.Exists(root) && cleanup.Elapsed < TimeSpan.FromSeconds(5))
            Thread.Sleep(100);
        return 0;
    }

    private static void Help()
    {
        string text = ProductConfig.ProductName + " " + BuildInfo.Version + "\r\n\r\n" +
            "일반 사용자 권한으로 실행하세요. 관리자 권한 실행은 지원하지 않습니다.\r\n" +
            "인수 없음: 설치 상태를 확인하고 필요한 설치/복구 후 앱을 엽니다.\r\n" +
            "--install: 설치하거나 업데이트합니다. 같거나 더 최신인 정상 설치는 보존합니다.\r\n" +
            "--repair: 같거나 이전 버전의 설치를 복구합니다. 최신 버전을 낮추지 않습니다.\r\n" +
            "--uninstall: 앱을 제거합니다. 사용자 데이터는 유지합니다.\r\n" +
            "--silent: 설치/복구/제거 중 대화상자를 표시하지 않습니다.\r\n" +
            "--no-launch: 설치/복구 후 앱을 열지 않습니다.\r\n" +
            "--help: 변경 없이 도움말을 표시합니다.\r\n\r\n" +
            "앱 옵션은 -- 뒤에 지정하세요: --version, --smoke-test, --no-browser,\r\n" +
            "--port <0..65535>, --data-dir <경로>\r\n" +
            "예: " + ProductConfig.PublicExe + " -- --port 18765\r\n\r\n" +
            "업데이트와 제거 전에는 실행 중인 앱 및 작업을 정상 종료하세요.\r\n" + ProductConfig.UpdateUrl;
        if (!AppLauncher.WriteConsole(text, false))
            MessageBox.Show(text, ProductConfig.ProductName, MessageBoxButtons.OK, MessageBoxIcon.Information);
    }

    [STAThread]
    private static int Main(string[] args)
    {
        bool silent = args.TakeWhile(arg => arg != "--").Contains("--silent");
        try
        {
            Options options = ParseOptions(args);
            silent = options.Silent;
            if (options.Request == Request.Help) { Help(); return 0; }
            if (AppLauncher.IsElevated())
                throw new LauncherFailure(10, "이 프로그램은 현재 사용자용입니다. 관리자 권한으로 실행을 해제하고 일반 사용자 권한으로 다시 실행하세요.");
            string local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            if (String.IsNullOrWhiteSpace(local)) throw new LauncherFailure(3, "현재 사용자의 데이터 폴더를 확인할 수 없습니다.");
            string root = Path.Combine(local, "Programs", ProductConfig.InstallSubdir);
            string data = Path.Combine(local, ProductConfig.DataSubdir, "data");
            diagnostic = DiagnosticLog.Create(data);
            Trace("start version=" + BuildInfo.Version + " request=" + options.Request);
            Version bundled = ParseVersion(BuildInfo.Version);
            using (var gate = new Mutex(false, AppLauncher.DownloadMutexName()))
            {
                bool acquired = false;
                AppLauncher.MaintenanceGuard maintenance = null;
                try
                {
                    Trace("download.wait");
                    try { acquired = gate.WaitOne(TimeSpan.FromMinutes(3)); }
                    catch (AbandonedMutexException) { acquired = true; }
                    if (!acquired) throw new LauncherFailure(6, "다른 설치 또는 제거 작업이 진행 중입니다. 완료된 뒤 다시 시도하세요.");
                    Trace("download.acquired");
                    Trace("maintenance.acquire");
                    maintenance = AppLauncher.AcquireMaintenance();
                    Trace("maintenance.acquired");
                    if (options.Request == Request.Uninstall) return Completed(Uninstall(root, data, options.Silent, maintenance));
                    Trace("inspect.before");
                    Installation installed = InspectInstallation(root, ReadRegistration());
                    TraceInstallation("inspect.after", installed);
                    ActionKind action = Decide(bundled, installed, options);
                    Trace("policy.action=" + action);
                    if (action == ActionKind.BlockUnknown)
                        throw new LauncherFailure(3, "기존 설치의 버전 또는 파일을 안전하게 확인할 수 없어 파일을 변경하지 않았습니다. " + installed.Reason + "\r\n기존 설치를 확인하거나 공식 최신 버전을 사용하세요.\r\n" + ProductConfig.UpdateUrl);
                    if (action == ActionKind.BlockNewer)
                        throw new LauncherFailure(4, "설치된 버전 " + installed.Version + "을(를) 이 다운로드 EXE " + bundled + "로 복구하거나 낮출 수 없습니다. 기존 파일을 보존했습니다. " + installed.Version + " 이상 버전의 다운로드 EXE를 사용하세요.\r\n" + ProductConfig.UpdateUrl);
                    if (action == ActionKind.Nothing) return Completed(0);
                    if (action == ActionKind.Launch) return Completed(LaunchInstalled(root, options.AppArguments, gate, ref acquired, maintenance));
                    Trace("app.stopped.check");
                    RequireStopped(data);
                    Trace("app.stopped.confirmed");
                    maintenance.Dispose(); // Setup takes this guard itself; never wait while owning it.
                    Trace("maintenance.released_for_setup");
                    RunSetup();
                    Trace("maintenance.reacquire_after_setup");
                    maintenance = AppLauncher.AcquireMaintenance();
                    Trace("maintenance.reacquired_after_setup");
                    Trace("inspect.after_setup.before");
                    Installation completed = InspectInstallation(root, ReadRegistration());
                    TraceInstallation("inspect.after_setup.after", completed);
                    if (completed.Kind != InstallationKind.Complete || completed.Version == null || completed.Version < bundled)
                        throw new LauncherFailure(8, "설치 후 파일 검증을 통과하지 못해 앱을 열지 않았습니다. 다운로드 EXE로 --repair를 다시 실행하세요.");
                    return Completed(options.NoLaunch ? 0 : LaunchInstalled(root, options.AppArguments, gate, ref acquired, maintenance));
                }
                finally
                {
                    if (maintenance != null) maintenance.Dispose();
                    if (acquired) gate.ReleaseMutex();
                    Trace("guards.released");
                }
            }
        }
        catch (Exception ex)
        {
            LauncherFailure failure = ex as LauncherFailure;
            int code = failure != null ? failure.Code : ex is ArgumentException ? 2 : ex is AppLauncher.MaintenanceBusyException ? 6 : 1;
            TraceFailure(ex, code);
            string message = failure != null || ex is ArgumentException || ex is AppLauncher.MaintenanceBusyException ? ex.Message :
                "작업을 완료할 수 없습니다. 설치 경로와 파일 접근 권한을 확인하고 다시 시도하세요. 오류 코드: " + code;
            Trace("error.console.before");
            AppLauncher.WriteConsole(message, true);
            Trace("error.console.after");
            if (!silent)
            {
                Trace("error.dialog.show");
                MessageBox.Show(message, ProductConfig.ProductName, MessageBoxButtons.OK, MessageBoxIcon.Warning);
                Trace("error.dialog.closed");
            }
            return Completed(code);
        }
    }
}
