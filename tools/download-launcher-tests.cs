// Framework-only policy tests. Compile both launcher sources with
// /main:DownloadLauncherTests; no embedded setup resource is required.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;

internal static class DownloadLauncherTests
{
    private static int assertions;

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    [return: MarshalAs(UnmanagedType.U1)]
    private static extern bool CreateSymbolicLink(string link, string target, int flags);

    [DllImport("kernel32.dll")]
    private static extern IntPtr GetConsoleWindow();

    private static void Equal<T>(T expected, T actual, string description)
    {
        assertions++;
        if (!EqualityComparer<T>.Default.Equals(expected, actual))
            throw new Exception(description + ": expected " + expected + ", got " + actual);
    }

    private static void Reject(Action action, string description)
    {
        assertions++;
        try { action(); }
        catch (InvalidDataException) { return; }
        catch (ArgumentException) { return; }
        throw new Exception("Accepted invalid input: " + description);
    }

    private static Version V(string value) { return DownloadLauncher.ParseVersion(value); }
    private static DownloadLauncher.Options O(params string[] args) { return DownloadLauncher.ParseOptions(args); }
    private static DownloadLauncher.Registration Registered(string version)
    {
        return new DownloadLauncher.Registration(true, true, version);
    }

    private sealed class Fixture : IDisposable
    {
        internal readonly string Root;
        internal readonly List<Dictionary<string, object>> Files = new List<Dictionary<string, object>>();
        internal readonly string Version;

        internal Fixture(string version)
        {
            Version = version;
            Root = Path.Combine(Path.GetTempPath(), "ArubaLauncherPolicy-" + Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(Root);
            // Deliberately independent of the production required-path list.
            foreach (string path in new[] {
                ProductConfig.ApplicationExe, "runtime/pythonw.exe", "runtime/python.exe",
                "runtime/python314.dll", "runtime/python314.zip", "server.py",
                "static/index.html", "static/style.css", "core/localweb/jobs.py", "product.json", "VERSION.txt"
            })
            {
                string full = Path.Combine(Root, path.Replace('/', Path.DirectorySeparatorChar));
                Directory.CreateDirectory(Path.GetDirectoryName(full));
                File.WriteAllText(full, path == "VERSION.txt" ? version : "fixture: " + path, new UTF8Encoding(false));
                string digest;
                using (SHA256 sha = SHA256.Create())
                using (FileStream input = File.OpenRead(full))
                    digest = BitConverter.ToString(sha.ComputeHash(input)).Replace("-", "").ToLowerInvariant();
                Files.Add(new Dictionary<string, object> { { "path", path }, { "sha256", digest } });
            }
            WriteManifest(version);
            File.WriteAllText(Path.Combine(Root, "unins000.exe"), "installer-owned");
            File.WriteAllText(Path.Combine(Root, "unins000.dat"), "installer-owned");
        }

        internal void WriteManifest(string version)
        {
            var manifest = new Dictionary<string, object> {
                { "productId", ProductConfig.ProductId }, { "version", version }, { "files", Files }
            };
            File.WriteAllText(Path.Combine(Root, "install-manifest.json"),
                new JavaScriptSerializer().Serialize(manifest), new UTF8Encoding(false));
        }

        internal DownloadLauncher.Installation Inspect(DownloadLauncher.Registration registration = null)
        {
            return DownloadLauncher.InspectInstallation(Root,
                registration ?? Registered(Version));
        }

        public void Dispose() { Directory.Delete(Root, true); }
    }

    private static void VersionRules()
    {
        Equal(true, V("1.10.0") > V("1.9.99"), "numeric minor ordering");
        Equal(new Version(65535, 65535, 65535), V("65535.65535.65535"), "supported numeric upper bound");
        Equal(new Version(1, 35, 0), V(" 1.35.0\r\n"), "marker whitespace");
        foreach (string value in new[] {
            null, "", "1.35", "1.35.0.0", "1.35.0-dev", "1.-1.0", "+1.35.0",
            "1. 35.0", "65536.0.0", "0.65536.0", "0.0.65536", "１.35.0", "1.35.0\0"
        }) Reject(delegate { V(value); }, "version " + value);
    }

    private static void CommandLineRules()
    {
        Equal(DownloadLauncher.Request.Automatic, O().Request, "default request");
        Equal(DownloadLauncher.Request.Help, O("--help").Request, "read-only help");
        var install = O("--install", "--silent", "--no-launch");
        Equal(true, install.Silent && install.NoLaunch, "unattended installation");
        Equal(true, O("--uninstall", "--silent").Silent, "unattended uninstall");
        var application = O("--", "--port", "0", "--data-dir", @"C:\Data with spaces\", "--no-browser");
        Equal("--port|0|--data-dir|C:\\Data with spaces\\|--no-browser",
            String.Join("|", application.AppArguments), "app arguments survive public parser");
        foreach (string[] invalid in new[] {
            new[] { "/SILENT" }, new[] { "/ALLUSERS" }, new[] { "/DIR=C:\\Elsewhere" },
            new[] { "--port", "1234" }, new[] { "--silent" }, new[] { "--no-launch" },
            new[] { "--install", "--repair" }, new[] { "--install", "--install" },
            new[] { "--uninstall", "--no-launch" }, new[] { "--help", "--install" },
            new[] { "--help", "--" }, new[] { "--uninstall", "--", "--version" },
            new[] { "--install", "--no-launch", "--", "--port", "0" },
            new[] { "--", "--repair" }, new[] { "--", "/SILENT" },
            new[] { "--", "--port", "65536" }
        }) Reject(delegate { O(invalid); }, String.Join(" ", invalid));

        Equal(true, AppLauncher.ParseArguments(new[] { "--smoke-test" }).Diagnostic, "smoke uses console Python");
        Equal(true, AppLauncher.ParseArguments(new[] { "--version" }).Diagnostic, "version uses console Python");
        Equal(false, AppLauncher.ParseArguments(new[] { "--port", "65535", "--no-browser" }).Diagnostic,
            "normal server uses windowless Python");
        foreach (string[] invalid in new[] {
            new[] { "--install" }, new[] { "--silent" }, new[] { "--" }, new[] { "/ALLUSERS" },
            new[] { "--port" }, new[] { "--port", "-1" }, new[] { "--port", "+1" },
            new[] { "--port", "1.5" }, new[] { "--port", "65536" }, new[] { "--data-dir", "" },
            new[] { "--data-dir", "--repair" }, new[] { "--port", "0", "--port", "1" },
            new[] { "--version", "--smoke-test" }
        }) Reject(delegate { AppLauncher.ParseArguments(invalid); }, "app " + String.Join(" ", invalid));
    }

    private static void DataDirectoryRules()
    {
        string basis = Path.Combine(Path.GetTempPath(), "ArubaPaths-" + Guid.NewGuid().ToString("N"));
        string caller = Path.Combine(basis, "caller");
        string installed = Path.Combine(basis, "Programs", "Application");
        string runtime = Path.Combine(basis, "portable-runtime");
        string canonicalData = Path.Combine(basis, "ConfiguredData", "data");
        var relative = AppLauncher.ParseArguments(new[] { "--data-dir", "saved-data" },
            caller, installed, runtime, canonicalData);
        Equal(Path.Combine(caller, "saved-data"), relative.DataDirectory,
            "relative data directory resolves against original caller directory");
        Equal(Path.Combine(caller, "saved-data"), relative.Values[1],
            "only absolute data directory reaches Python");
        var defaults = AppLauncher.ParseArguments(new[] { "--no-browser" },
            caller, installed, runtime, canonicalData);
        Equal(canonicalData, defaults.DataDirectory, "configured product default overrides Python legacy default");
        Equal("--no-browser|--data-dir|" + canonicalData, String.Join("|", defaults.Values),
            "default directory is explicitly passed to Python");
        Equal("--version", String.Join("|", AppLauncher.ParseArguments(new[] { "--version" },
            caller, installed, runtime, canonicalData).Values), "version remains a standalone logical request");
        foreach (string path in new[] {
            installed, Path.Combine(installed, "data"), Path.Combine(installed.ToUpperInvariant(), "DATA"),
            runtime, Path.Combine(runtime, "nested", "data"),
            Path.Combine(caller, "..", "Programs", "Application", "data")
        })
            Reject(delegate { AppLauncher.ParseArguments(new[] { "--data-dir", path },
                caller, installed, runtime, canonicalData); }, "program-tree data directory " + path);
        Equal(Path.Combine(basis, "Programs", "Application-other", "data"),
            AppLauncher.ParseArguments(new[] { "--data-dir", Path.Combine(basis, "Programs", "Application-other", "data") },
                caller, installed, runtime, canonicalData).DataDirectory,
            "a sibling sharing a textual prefix is not inside the installation");

        string publicRoot = AppLauncher.CanonicalProgramRoot();
        Reject(delegate { O("--", "--data-dir", Path.Combine(publicRoot, "data")); },
            "public entry rejects canonical program data before installation");
        Reject(delegate { AppLauncher.ParseArguments(new[] { "--data-dir", Path.Combine(publicRoot.ToUpperInvariant(), "data") }); },
            "installed entry rejects canonical program data with alternate case");
        string relativePublic = "launcher-relative-" + Guid.NewGuid().ToString("N");
        var publicArgs = O("--", "--data-dir", relativePublic).AppArguments;
        Equal(Path.Combine(Environment.CurrentDirectory, relativePublic), publicArgs[1],
            "public parser resolves relative arguments before changing child working directory");
        Equal(false, Directory.Exists(basis), "path validation creates no directories");
    }

    private static void DiagnosticProcessRules()
    {
        if (Environment.OSVersion.Platform != PlatformID.Win32NT) return;
        foreach (bool diagnostic in new[] { true, false })
        {
            string readyName = @"Local\ArubaDiagnosticReady." + Guid.NewGuid().ToString("N");
            string releaseName = @"Local\ArubaDiagnosticRelease." + Guid.NewGuid().ToString("N");
            using (var ready = new EventWaitHandle(false, EventResetMode.ManualReset, readyName))
            using (var release = new EventWaitHandle(false, EventResetMode.ManualReset, releaseName))
            using (var process = new Process())
            {
                var output = new List<string>();
                var error = new List<string>();
                process.StartInfo = new ProcessStartInfo(System.Reflection.Assembly.GetExecutingAssembly().Location) {
                    UseShellExecute = false,
                    CreateNoWindow = true,
                    Arguments = String.Join(" ", new[] { "--diagnostic-child", readyName,
                        diagnostic ? "-" : releaseName }.Select(AppLauncher.Quote))
                };
                AppLauncher.ConfigureDiagnosticOutput(process, delegate(string value, bool isError) {
                    lock (output) { if (isError) error.Add(value); else output.Add(value); }
                });
                process.Start();
                process.BeginOutputReadLine();
                process.BeginErrorReadLine();
                try
                {
                    Equal(diagnostic ? 23 : 0, DownloadLauncher.WaitForApplication(process, ready, diagnostic),
                        diagnostic ? "diagnostics propagate real child failure after startup" : "normal GUI launch detaches after startup");
                    if (!diagnostic) Equal(false, process.HasExited, "normal launch does not wait for server lifetime");
                }
                finally { release.Set(); process.WaitForExit(); }
                Equal("diagnostic stdout", String.Join("|", output), "diagnostic stdout is forwarded");
                Equal("diagnostic stderr", String.Join("|", error), "diagnostic stderr is forwarded separately");
            }
        }
    }

    private static void RuntimeHandoffRules()
    {
        if (Environment.OSVersion.Platform != PlatformID.Win32NT) return;
        string previous = Environment.GetEnvironmentVariable(AppLauncher.StartupEventVariable);
        string readyName = AppLauncher.NewStartupEventName();
        string prefix = @"Local\ArubaRuntimeHandoff." + Guid.NewGuid().ToString("N");
        try
        {
            Environment.SetEnvironmentVariable(AppLauncher.StartupEventVariable, readyName);
            using (var ready = new EventWaitHandle(false, EventResetMode.ManualReset, readyName))
            using (var spawned = new EventWaitHandle(false, EventResetMode.ManualReset, prefix + ".Spawned"))
            using (var allowReady = new EventWaitHandle(false, EventResetMode.ManualReset, prefix + ".AllowReady"))
            using (var release = new EventWaitHandle(false, EventResetMode.ManualReset, prefix + ".Release"))
            using (var completed = new ManualResetEvent(false))
            using (var process = new Process())
            {
                process.StartInfo = new ProcessStartInfo(System.Reflection.Assembly.GetExecutingAssembly().Location) {
                    UseShellExecute = false, CreateNoWindow = true,
                    Arguments = String.Join(" ", new[] { "--runtime-ready-child", prefix }.Select(AppLauncher.Quote))
                };
                AppLauncher.ConfigureRuntimeHandoff(process.StartInfo, false);
                int status = -1;
                Exception failure = null;
                var waiter = new Thread(delegate() {
                    try { status = DownloadLauncher.WaitForApplication(process, ready, false); }
                    catch (Exception ex) { failure = ex; }
                    finally { completed.Set(); }
                });
                waiter.IsBackground = true;
                process.Start();
                try
                {
                    Equal(true, spawned.WaitOne(5000), "runtime child starts and receives the validated handoff");
                    waiter.Start();
                    Equal(false, completed.WaitOne(250), "process creation alone is not application readiness");
                    Equal(false, process.HasExited, "runtime is still waiting before application readiness");
                    allowReady.Set();
                    Equal(true, completed.WaitOne(5000), "real runtime readiness releases the public launcher");
                    if (failure != null) throw failure;
                    Equal(0, status, "normal launch succeeds after runtime readiness");
                    Equal(false, process.HasExited, "healthy GUI detaches while runtime remains alive");
                }
                finally
                {
                    allowReady.Set();
                    release.Set();
                    process.WaitForExit();
                    if ((waiter.ThreadState & System.Threading.ThreadState.Unstarted) == 0) waiter.Join(5000);
                }
            }

            foreach (int exitCode in new[] { 0, 23 })
            using (var ready = new EventWaitHandle(false, EventResetMode.ManualReset))
            using (var process = new Process())
            {
                process.StartInfo = new ProcessStartInfo(System.Reflection.Assembly.GetExecutingAssembly().Location) {
                    UseShellExecute = false, CreateNoWindow = true,
                    Arguments = "--exit-without-ready " + exitCode.ToString(System.Globalization.CultureInfo.InvariantCulture)
                };
                process.Start();
                try
                {
                    DownloadLauncher.WaitForApplication(process, ready, false);
                    throw new Exception("An unsignaled runtime exit was reported as a successful GUI launch");
                }
                catch (DownloadLauncher.LauncherFailure ex)
                {
                    Equal(9, ex.Code, "runtime exit without readiness remains a public startup failure");
                }
                finally { process.WaitForExit(); }
                Equal(exitCode, process.ExitCode, "startup wait observes actual child completion");
            }

            foreach (int exitCode in new[] { 0, 23 })
            {
                string name = AppLauncher.NewStartupEventName();
                using (var ready = new EventWaitHandle(false, EventResetMode.ManualReset, name))
                using (var process = new Process())
                {
                    process.StartInfo = new ProcessStartInfo(System.Reflection.Assembly.GetExecutingAssembly().Location) {
                        UseShellExecute = false, CreateNoWindow = true,
                        Arguments = String.Join(" ", new[] { "--ready-then-exit", name,
                            exitCode.ToString(System.Globalization.CultureInfo.InvariantCulture) }.Select(AppLauncher.Quote))
                    };
                    process.Start();
                    process.WaitForExit();
                    if (exitCode == 0)
                        Equal(0, DownloadLauncher.WaitForApplication(process, ready, false),
                            "acknowledged clean duplicate exit remains successful");
                    else
                    {
                        try
                        {
                            DownloadLauncher.WaitForApplication(process, ready, false);
                            throw new Exception("An already failed runtime was reported as a successful GUI launch");
                        }
                        catch (DownloadLauncher.LauncherFailure ex)
                        {
                            Equal(9, ex.Code, "observable nonzero child exit remains a startup failure despite readiness");
                        }
                    }
                }
            }

            Environment.SetEnvironmentVariable(AppLauncher.StartupEventVariable, prefix + ".Unrelated");
            var invalid = new ProcessStartInfo();
            AppLauncher.ConfigureRuntimeHandoff(invalid, false);
            Equal(null, invalid.EnvironmentVariables[AppLauncher.StartupEventVariable],
                "unrelated event namespace is not passed to the runtime");

            string stale = AppLauncher.NewStartupEventName();
            Environment.SetEnvironmentVariable(AppLauncher.StartupEventVariable, stale);
            Equal(null, AppLauncher.ValidatedStartupEventName(), "a stale event name does not claim launcher error UI");
            using (var wrongType = new Mutex(false, stale))
                Equal(null, AppLauncher.ValidatedStartupEventName(), "another kernel object cannot claim runtime readiness");

            string diagnosticReady = AppLauncher.NewStartupEventName();
            Environment.SetEnvironmentVariable(AppLauncher.StartupEventVariable, diagnosticReady);
            using (var handoff = new EventWaitHandle(false, EventResetMode.ManualReset, diagnosticReady))
            using (var process = new Process())
            {
                var output = new List<string>();
                var error = new List<string>();
                process.StartInfo = new ProcessStartInfo(System.Reflection.Assembly.GetExecutingAssembly().Location) {
                    UseShellExecute = false, CreateNoWindow = true, Arguments = "--console-child"
                };
                AppLauncher.ConfigureRuntimeHandoff(process.StartInfo, true);
                AppLauncher.ConfigureDiagnosticOutput(process, delegate(string value, bool isError) {
                    lock (output) { if (isError) error.Add(value); else output.Add(value); }
                });
                process.Start();
                process.BeginOutputReadLine();
                process.BeginErrorReadLine();
                process.WaitForExit();
                Equal(0, process.ExitCode, "real forwarding writes to redirected handles without a console or runtime handoff");
                Equal("진단 stdout: 한글 2930F", String.Join("|", output), "redirected stdout preserves UTF-8 Korean text");
                Equal("진단 stderr: 오류 2930F", String.Join("|", error), "redirected stderr preserves UTF-8 Korean text");
                Equal(false, handoff.WaitOne(0), "diagnostic runtime cannot emit normal GUI readiness");
            }
        }
        finally { Environment.SetEnvironmentVariable(AppLauncher.StartupEventVariable, previous); }
    }

    private static void PolicyRules()
    {
        Version bundled = V("1.35.0");
        var missing = new DownloadLauncher.Installation(DownloadLauncher.InstallationKind.Missing, null, "");
        var unknown = new DownloadLauncher.Installation(DownloadLauncher.InstallationKind.Unknown, null, "");
        Equal(DownloadLauncher.ActionKind.Install, DownloadLauncher.Decide(bundled, missing, O()), "first click installs");
        Equal(DownloadLauncher.ActionKind.Install, DownloadLauncher.Decide(bundled, missing, O("--repair")), "repair missing install");
        Equal(DownloadLauncher.ActionKind.BlockUnknown, DownloadLauncher.Decide(bundled, unknown, O()), "unknown fails closed");
        Equal(DownloadLauncher.ActionKind.BlockUnknown,
            DownloadLauncher.Decide(bundled, unknown, O("--install")), "explicit install cannot bypass unknown version");
        Equal(DownloadLauncher.ActionKind.Uninstall,
            DownloadLauncher.Decide(bundled, unknown, O("--uninstall")), "explicit removal independent of version");
        Equal(DownloadLauncher.ActionKind.Nothing,
            DownloadLauncher.Decide(bundled, null, O("--help")), "help requires no installation inspection");

        foreach (string version in new[] { "1.34.9", "1.35.0", "1.36.0" })
        using (var f = new Fixture(version))
        {
            DownloadLauncher.Installation state = f.Inspect(Registered(version));
            Equal(DownloadLauncher.InstallationKind.Complete, state.Kind, "healthy fixture " + version);
            DownloadLauncher.ActionKind expected = version == "1.34.9"
                ? DownloadLauncher.ActionKind.Install : DownloadLauncher.ActionKind.Launch;
            Equal(expected, DownloadLauncher.Decide(bundled, state, O()), "healthy selection " + version);
            Equal(version == "1.34.9" ? DownloadLauncher.ActionKind.Install : DownloadLauncher.ActionKind.Nothing,
                DownloadLauncher.Decide(bundled, state, O("--install", "--no-launch")), "idempotent explicit install " + version);
            Equal(version == "1.36.0" ? DownloadLauncher.ActionKind.BlockNewer : DownloadLauncher.ActionKind.Repair,
                DownloadLauncher.Decide(bundled, state, O("--repair")), "repair refuses downgrade " + version);

            File.Delete(Path.Combine(f.Root, "static", "style.css"));
            state = f.Inspect(Registered(version));
            Equal(DownloadLauncher.InstallationKind.Incomplete, state.Kind, "missing listed asset " + version);
            foreach (var option in new[] { O(), O("--install"), O("--repair") })
                Equal(version == "1.36.0" ? DownloadLauncher.ActionKind.BlockNewer : DownloadLauncher.ActionKind.Repair,
                    DownloadLauncher.Decide(bundled, state, option), "incomplete policy " + version + " " + option.Request);
        }
    }

    private static void InventoryRules()
    {
        using (var f = new Fixture("1.35.0"))
        {
            File.WriteAllText(Path.Combine(f.Root, "unins000.exe"), "installer-owned");
            File.WriteAllText(Path.Combine(f.Root, "unins000.dat"), "installer-owned");
            Equal(DownloadLauncher.InstallationKind.Complete, f.Inspect().Kind, "Inno bookkeeping is not staged payload");
            File.WriteAllText(Path.Combine(f.Root, "core", "localweb", "injected.py"), "unexpected module");
            Equal(DownloadLauncher.InstallationKind.Incomplete, f.Inspect().Kind, "unlisted file invalidates full inventory");
        }
        using (var f = new Fixture("1.35.0"))
        {
            string asset = Path.Combine(f.Root, "static", "style.css");
            byte[] bytes = File.ReadAllBytes(asset);
            bytes[0] ^= 1;
            File.WriteAllBytes(asset, bytes);
            Equal(DownloadLauncher.InstallationKind.Incomplete, f.Inspect().Kind, "same-size corruption is detected by hash");
        }
        using (var f = new Fixture("1.35.0"))
        {
            f.Files.RemoveAll(item => (string)item["path"] == "runtime/python314.dll");
            f.WriteManifest("1.35.0");
            Equal(DownloadLauncher.InstallationKind.Incomplete, f.Inspect().Kind, "required file cannot be omitted from manifest");
        }
        using (var f = new Fixture("1.35.0"))
        {
            var first = f.Files[0];
            f.Files.Add(new Dictionary<string, object> {
                { "path", ((string)first["path"]).ToUpperInvariant() }, { "sha256", first["sha256"] }
            });
            f.WriteManifest("1.35.0");
            Equal(DownloadLauncher.InstallationKind.Incomplete, f.Inspect().Kind, "case-insensitive duplicate path rejected");
        }
        foreach (string path in new[] {
            "../outside.txt", "core/../server.py", "./server.py", "/outside.txt", @"C:\outside.txt",
            @"\\server\share\x", "C:relative.txt", "core//x.py", "core/", "core/name. ",
            "core/NUL.txt", "server.py:payload", "install-manifest.json"
        })
        using (var f = new Fixture("1.35.0"))
        {
            f.Files.Add(new Dictionary<string, object> { { "path", path }, { "sha256", new string('0', 64) } });
            f.WriteManifest("1.35.0");
            Equal(DownloadLauncher.InstallationKind.Incomplete, f.Inspect().Kind, "unsafe manifest path " + path);
        }
        using (var f = new Fixture("1.35.0"))
        {
            File.WriteAllText(Path.Combine(f.Root, "install-manifest.json"), "{broken JSON");
            Equal(DownloadLauncher.InstallationKind.Incomplete, f.Inspect().Kind, "known version permits corrupt-manifest repair");
        }
        using (var f = new Fixture("1.35.0"))
        {
            f.Files[0]["sha256"] = new string('g', 64);
            f.WriteManifest("1.35.0");
            Equal(DownloadLauncher.InstallationKind.Incomplete, f.Inspect().Kind, "nonhex digest is rejected");
        }
        using (var f = new Fixture("1.35.0"))
        {
            using (var file = new FileStream(Path.Combine(f.Root, "install-manifest.json"), FileMode.Create))
                file.SetLength(17 * 1024 * 1024);
            Equal(DownloadLauncher.InstallationKind.Incomplete, f.Inspect().Kind, "oversized manifest rejected before parsing");
        }
    }

    private static void VersionEvidenceRules()
    {
        string missing = Path.Combine(Path.GetTempPath(), "ArubaLauncherMissing-" + Guid.NewGuid().ToString("N"));
        Equal(DownloadLauncher.InstallationKind.Missing,
            DownloadLauncher.InspectInstallation(missing, new DownloadLauncher.Registration(false, true, null)).Kind,
            "absent root and registration");
        Equal(false, Directory.Exists(missing), "inspection never creates missing root");
        Equal(false, DownloadLauncher.UninstallReady(missing,
            new DownloadLauncher.Registration(false, true, null)), "absent product uninstall is idempotent");
        Reject(delegate { DownloadLauncher.UninstallReady(missing, Registered("1.35.0")); },
            "missing uninstaller with surviving registration requires repair");
        Equal(DownloadLauncher.InstallationKind.Incomplete,
            DownloadLauncher.InspectInstallation(missing, Registered("1.36.0")).Kind, "registration survives missing root");
        using (var f = new Fixture("1.35.0"))
        {
            Equal(DownloadLauncher.InstallationKind.Incomplete,
                f.Inspect(new DownloadLauncher.Registration(false, true, null)).Kind,
                "missing per-user registration triggers repair");
            Equal(true, DownloadLauncher.UninstallReady(f.Root, Registered("1.35.0")), "complete uninstall preflight");
            File.Delete(Path.Combine(f.Root, "unins000.exe"));
            Equal(DownloadLauncher.InstallationKind.Incomplete, f.Inspect().Kind,
                "missing registered uninstaller triggers repair");
            Reject(delegate { DownloadLauncher.UninstallReady(f.Root, Registered("1.35.0")); },
                "existing program files cannot silently skip missing uninstaller");
            File.WriteAllText(Path.Combine(f.Root, "unins000.exe"), "installer-owned");
            File.Delete(Path.Combine(f.Root, "unins000.dat"));
            Equal(DownloadLauncher.InstallationKind.Incomplete, f.Inspect().Kind,
                "missing uninstall metadata triggers repair");
            Reject(delegate { DownloadLauncher.UninstallReady(f.Root, Registered("1.35.0")); },
                "uninstall cannot run without its metadata");
        }
        using (var f = new Fixture("1.35.0"))
        {
            var state = f.Inspect(Registered("1.36.0"));
            Equal(V("1.36.0"), state.Version, "higher registry version is downgrade floor");
            Equal(DownloadLauncher.InstallationKind.Incomplete, state.Kind, "conflicting metadata is incomplete");
            Equal(DownloadLauncher.ActionKind.BlockNewer,
                DownloadLauncher.Decide(V("1.35.0"), state, O("--install")), "registry conflict cannot force downgrade");
            File.Delete(Path.Combine(f.Root, "VERSION.txt"));
            Equal(V("1.36.0"), f.Inspect(Registered("1.36.0")).Version, "registry floor survives missing marker");
        }
        using (var f = new Fixture("1.35.0"))
        {
            f.WriteManifest("1.36.0");
            Equal(V("1.36.0"), f.Inspect().Version, "newer manifest is also a downgrade floor");
            Equal(DownloadLauncher.InstallationKind.Incomplete, f.Inspect().Kind, "manifest-marker conflict");
        }
        using (var f = new Fixture("1.35.0"))
        {
            File.WriteAllText(Path.Combine(f.Root, "INSTALLING.txt"), "1.36.0");
            Reject(delegate { AppLauncher.RequireCompletedInstallation(f.Root); },
                "installed application cannot run interrupted payload even through a shortcut");
            var state = f.Inspect(Registered("1.35.0"));
            Equal(V("1.36.0"), state.Version, "interrupted newer install preserves target floor");
            Equal(DownloadLauncher.InstallationKind.Incomplete, state.Kind, "interrupted marker prevents healthy classification");
            Equal(DownloadLauncher.ActionKind.BlockNewer,
                DownloadLauncher.Decide(V("1.35.0"), state, O("--repair")), "old wrapper cannot roll back interrupted update");
            File.WriteAllText(Path.Combine(f.Root, "INSTALLING.txt"), "1.35.0");
            Equal(DownloadLauncher.ActionKind.Repair,
                DownloadLauncher.Decide(V("1.35.0"), f.Inspect(), O()), "matching wrapper can finish interrupted install");
            File.WriteAllText(Path.Combine(f.Root, "INSTALLING.txt"), "unknown");
            Equal(DownloadLauncher.InstallationKind.Unknown, f.Inspect().Kind, "unparseable interrupted marker fails closed");
        }
        using (var f = new Fixture("1.35.0"))
        {
            File.WriteAllText(Path.Combine(f.Root, "VERSION.txt"), "invalid");
            Equal(DownloadLauncher.InstallationKind.Unknown, f.Inspect().Kind, "unreadable version evidence preserves files");
            File.WriteAllText(Path.Combine(f.Root, "VERSION.txt"), new string('1', 100));
            Equal(DownloadLauncher.InstallationKind.Unknown, f.Inspect().Kind, "oversized marker fails closed");
        }
        using (var f = new Fixture("1.35.0"))
        {
            Equal(DownloadLauncher.InstallationKind.Unknown,
                f.Inspect(new DownloadLauncher.Registration(true, false, null)).Kind, "unreadable registry fails closed");
            Equal(DownloadLauncher.InstallationKind.Unknown,
                f.Inspect(Registered("not-a-version")).Kind, "invalid registry floor fails closed");
        }
    }

    private static void BusyAndQuotingRules()
    {
        Equal("\"\"", DownloadLauncher.Quote(""), "empty argument quoting");
        Equal("\"C:\\Path With Spaces\\\\\"", DownloadLauncher.Quote(@"C:\Path With Spaces\"), "trailing slash quoting");
        Equal("\"a\\\"b\"", DownloadLauncher.Quote("a\"b"), "embedded quote escaping");
        Equal("\"한글 경로\"", DownloadLauncher.Quote("한글 경로"), "Unicode preserved");
        if (Environment.OSVersion.Platform != PlatformID.Win32NT)
        {
            Console.WriteLine("Windows mutex/byte-lock checks skipped on this OS.");
            return;
        }
        string data = Path.Combine(Path.GetTempPath(), "ArubaLauncherLock-" + Guid.NewGuid().ToString("N"));
        string name = @"Local\ArubaLauncherTest." + Guid.NewGuid().ToString("N");
        try
        {
            using (var maintenance = AppLauncher.AcquireMaintenance())
            {
                Exception startupFailure = null;
                var startup = new Thread(delegate() {
                    try { using (var blocked = AppLauncher.AcquireMaintenance()) { } }
                    catch (Exception ex) { startupFailure = ex; }
                });
                startup.IsBackground = true;
                startup.Start();
                Equal(true, startup.Join(5000), "maintenance contention fails promptly without waiting on native installer");
                Equal(true, startupFailure is AppLauncher.MaintenanceBusyException,
                    "maintenance ownership excludes another startup thread");
            }
            using (var available = AppLauncher.AcquireMaintenance()) { }
            Equal(false, DownloadLauncher.IsApplicationBusy(data, name), "missing data does not create a busy marker");
            Equal(false, Directory.Exists(data), "busy inspection is read-only");
            Directory.CreateDirectory(data);
            string path = Path.Combine(data, "instance.lock");
            File.WriteAllText(path, "0");
            Equal(false, DownloadLauncher.IsApplicationBusy(data, name), "stale unlocked marker is not busy");
            using (var active = new FileStream(path, FileMode.Open, FileAccess.ReadWrite, FileShare.ReadWrite))
            {
                active.Lock(0, 1);
                Equal(true, DownloadLauncher.IsApplicationBusy(data, name), "legacy byte-range lock blocks mutation");
                active.Unlock(0, 1);
            }
            using (var app = new Mutex(false, name))
                Equal(true, DownloadLauncher.IsApplicationBusy(data, name), "named handle existence blocks mutation without mutex ownership");
            Equal(false, DownloadLauncher.IsApplicationBusy(data, name), "closed app handle releases busy state");

            string previousEvent = Environment.GetEnvironmentVariable(AppLauncher.StartupEventVariable);
            try
            {
                string readyName = AppLauncher.NewStartupEventName();
                using (var ready = new EventWaitHandle(false, EventResetMode.ManualReset, readyName))
                {
                    Environment.SetEnvironmentVariable(AppLauncher.StartupEventVariable, readyName);
                    AppLauncher.SignalStartup();
                    Equal(true, ready.WaitOne(0), "installed app acknowledges launcher startup handoff");
                }
                using (var unrelated = new EventWaitHandle(false, EventResetMode.ManualReset, name + ".unrelated"))
                {
                    Environment.SetEnvironmentVariable(AppLauncher.StartupEventVariable, name + ".unrelated");
                    AppLauncher.SignalStartup();
                    Equal(false, unrelated.WaitOne(0), "startup handoff cannot signal another event namespace");
                }
            }
            finally { Environment.SetEnvironmentVariable(AppLauncher.StartupEventVariable, previousEvent); }

            using (var f = new Fixture("1.35.0"))
            {
                using (var unavailable = new FileStream(Path.Combine(f.Root, "VERSION.txt"),
                    FileMode.Open, FileAccess.ReadWrite, FileShare.None))
                    Equal(DownloadLauncher.InstallationKind.Unknown, f.Inspect().Kind,
                        "unreadable metadata is not silently repaired");
                string link = Path.Combine(f.Root, "redirect");
                bool created = CreateSymbolicLink(link, data, 3) || CreateSymbolicLink(link, data, 1);
                if (!created)
                {
                    int error = Marshal.GetLastWin32Error();
                    if (error != 1314) throw new Exception("Could not create reparse fixture: " + error);
                    Console.WriteLine("Reparse fixture skipped: symlink privilege is unavailable.");
                }
                else
                {
                    try
                    {
                        Equal(DownloadLauncher.InstallationKind.Unknown, f.Inspect().Kind,
                            "nested reparse path blocks repair instead of following target");
                        Equal(true, File.Exists(path), "outside target stays intact after inspection");
                    }
                    finally { Directory.Delete(link); }
                }
            }
        }
        finally { if (Directory.Exists(data)) Directory.Delete(data, true); }
    }

    private static int Main(string[] args)
    {
        if (args.Length == 1 && args[0] == "--console-child")
        {
            if (GetConsoleWindow() != IntPtr.Zero ||
                Environment.GetEnvironmentVariable(AppLauncher.StartupEventVariable) != null) return 25;
            bool output = AppLauncher.WriteConsole("진단 stdout: 한글 2930F", false);
            bool error = AppLauncher.WriteConsole("진단 stderr: 오류 2930F", true);
            return output && error && GetConsoleWindow() == IntPtr.Zero ? 0 : 26;
        }
        if (args.Length == 2 && args[0] == "--exit-without-ready")
            return Int32.Parse(args[1], System.Globalization.CultureInfo.InvariantCulture);
        if (args.Length == 3 && args[0] == "--ready-then-exit")
        {
            using (var ready = EventWaitHandle.OpenExisting(args[1])) ready.Set();
            return Int32.Parse(args[2], System.Globalization.CultureInfo.InvariantCulture);
        }
        if (args.Length == 2 && args[0] == "--runtime-ready-child")
        {
            string name = Environment.GetEnvironmentVariable(AppLauncher.StartupEventVariable);
            if (name == null) return 25;
            using (var ready = EventWaitHandle.OpenExisting(name))
            using (var spawned = EventWaitHandle.OpenExisting(args[1] + ".Spawned"))
            using (var allowReady = EventWaitHandle.OpenExisting(args[1] + ".AllowReady"))
            using (var release = EventWaitHandle.OpenExisting(args[1] + ".Release"))
            {
                spawned.Set();
                if (!allowReady.WaitOne(TimeSpan.FromSeconds(10))) return 24;
                ready.Set();
                return release.WaitOne(TimeSpan.FromSeconds(20)) ? 0 : 24;
            }
        }
        if (args.Length == 3 && args[0] == "--diagnostic-child")
        {
            using (EventWaitHandle ready = EventWaitHandle.OpenExisting(args[1])) ready.Set();
            if (args[2] != "-")
                using (EventWaitHandle release = EventWaitHandle.OpenExisting(args[2]))
                    if (!release.WaitOne(TimeSpan.FromSeconds(20))) return 24;
            Console.WriteLine("diagnostic stdout");
            Console.Error.WriteLine("diagnostic stderr");
            return 23;
        }
        try
        {
            VersionRules();
            CommandLineRules();
            DataDirectoryRules();
            DiagnosticProcessRules();
            RuntimeHandoffRules();
            PolicyRules();
            InventoryRules();
            VersionEvidenceRules();
            BusyAndQuotingRules();
            Console.WriteLine("Launcher policy tests passed: " + assertions + " assertions.");
            return 0;
        }
        catch (Exception ex)
        {
            Console.Error.WriteLine(ex);
            return 1;
        }
    }
}
