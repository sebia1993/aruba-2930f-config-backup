#requires -Version 7.0
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Installer,
    [Parameter(Mandatory)][string]$Previous,
    [Parameter(Mandatory)][string]$Newer,
    [Parameter(Mandatory)][string]$Output,
    [string]$Product = (Join-Path $PSScriptRoot '..\packaging\windows-product.json'),
    [ValidateRange(120,1800)][int]$TimeoutSeconds = 900,
    [switch]$AllowNonHostedFixture
)

$ErrorActionPreference = 'Stop'
$hosted = $env:GITHUB_ACTIONS -eq 'true' -and $env:RUNNER_ENVIRONMENT -eq 'github-hosted'
if (!$hosted -and !$AllowNonHostedFixture) {
    throw 'This fixture creates a disposable Windows account. Use an ephemeral GitHub-hosted Actions runner, or explicitly opt in with -AllowNonHostedFixture on a disposable Windows test machine.'
}
$principal = [Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
if (!$principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'The account-creation harness needs an administrator host token; the actual EXE trials use a new standard-user token.'
}
$installerPath = (Resolve-Path -LiteralPath $Installer).Path
$previousPath = (Resolve-Path -LiteralPath $Previous).Path
$newerPath = (Resolve-Path -LiteralPath $Newer).Path
$productPath = (Resolve-Path -LiteralPath $Product).Path
$trialPath = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot 'installed_distribution_validation.py')).Path
$python = (Get-Command python.exe -ErrorAction Stop).Source
$outputPath = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Output)
$outputParent = Split-Path -Parent $outputPath
[IO.Directory]::CreateDirectory($outputParent) | Out-Null
$name = 'A2930Fixture' + [guid]::NewGuid().ToString('N').Substring(0,8)
$root = Join-Path $env:ProgramData ('Aruba2930F-CI-' + [guid]::NewGuid().ToString('N'))
$resultDirectory = Join-Path $root 'results'
$receipt = Join-Path $resultDirectory 'lifecycle.json'
$created = $false
$profileCleanupDeferred = $false
$accountCleanupDeferred = $false
$filesCleanupDeferred = $false
$hostFailure = $null
$hostDiagnostics = $null
$hostDiagnosticFailure = $null
$remainingFixtureProcesses = @()
$processInspectionFailed = $false
$commandArguments = $null
$exitCode = $null
$sid = $null
$desktopLease = $null
$desktopAclRestored = $false
$namespaceLease = $null
$namespaceAclRestored = $false
$appContainerNamespaceLease = $null
$appContainerNamespaceAclRestored = $false
$windowStationsNamespaceLease = $null
$windowStationsNamespaceAclRestored = $false
$sessionRootLease = $null
$sessionRootAclRestored = $false
$sessionRootLeaseError = $null
$restrictedNamespaceLease = $null
$restrictedNamespaceAclRestored = $false
$restrictedNamespaceLeaseError = $null
$dosDevicesNamespaceLease = $null
$dosDevicesNamespaceAclRestored = $false
$dosDevicesNamespaceLeaseError = $null
$namedPipeAppContainerLease = $null
$namedPipeAppContainerAclRestored = $false
$namedPipeAppContainerLeaseError = $null
$edgeTraceSource = 'Aruba2930FEdgeStop-' + [guid]::NewGuid().ToString('N')
$edgeTraceRegistered = $false
$edgeTraceError = $null
$edgeProcessStops = @()
$fixtureStartUtc = [DateTime]::UtcNow.AddSeconds(-2)
$failureEventLogSummary = @()
$childLaunches = @()
$cdbLowBoxTrace = $null
$expectedHashes = @{
    installer = (Get-FileHash -LiteralPath $installerPath -Algorithm SHA256).Hash.ToLowerInvariant()
    previous = (Get-FileHash -LiteralPath $previousPath -Algorithm SHA256).Hash.ToLowerInvariant()
    newer = (Get-FileHash -LiteralPath $newerPath -Algorithm SHA256).Hash.ToLowerInvariant()
}

# Passing a NULL environment block is intentional. Windows derives the child
# environment from the new user's loaded profile, not the administrator runner.
# The Python trial independently checks its token, profile and shell folders.
try {
Add-Type -TypeDefinition @'
using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Globalization;
using System.Runtime.InteropServices;
using System.Security;
using System.Security.AccessControl;
using System.Security.Principal;
using System.Text;

public static class ArubaDistributionFixtureLogon {
    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    private struct StartupInfo {
        public uint cb;
        public string reserved, desktop, title;
        public uint x, y, xSize, ySize, xChars, yChars, fill, flags;
        public ushort show, reserved2;
        public IntPtr reservedPtr, stdIn, stdOut, stdErr;
    }
    [StructLayout(LayoutKind.Sequential)]
    private struct ProcessInfo {
        public IntPtr process, thread;
        public uint pid, tid;
    }
    [StructLayout(LayoutKind.Sequential)]
    private struct SidAndAttributes {
        public IntPtr sid;
        public uint attributes;
    }
    [StructLayout(LayoutKind.Sequential)]
    private struct TokenGroupsOne {
        public uint count;
        public SidAndAttributes group;
    }
    [StructLayout(LayoutKind.Sequential)]
    private struct UnicodeString {
        public ushort length, maximumLength;
        public IntPtr buffer;
    }
    [StructLayout(LayoutKind.Sequential)]
    private struct ObjectAttributes {
        public uint length;
        public IntPtr rootDirectory, objectName;
        public uint attributes;
        public IntPtr securityDescriptor, securityQualityOfService;
    }
    [DllImport("advapi32.dll", CharSet = CharSet.Unicode, SetLastError = true, ExactSpelling = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool CreateProcessWithLogonW(
        string user, string domain, IntPtr password, uint logonFlags,
        string application, StringBuilder commandLine, uint creationFlags,
        IntPtr environment, string directory, ref StartupInfo startup, out ProcessInfo info);
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern uint WaitForSingleObject(IntPtr handle, uint milliseconds);
    [DllImport("kernel32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool GetExitCodeProcess(IntPtr process, out uint exitCode);
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern uint ResumeThread(IntPtr thread);
    [DllImport("advapi32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool OpenProcessToken(IntPtr process, uint access, out IntPtr token);
    [DllImport("advapi32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool GetTokenInformation(IntPtr token, int information, IntPtr buffer, uint length, out uint needed);
    [DllImport("kernel32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool TerminateProcess(IntPtr process, uint code);
    [DllImport("kernel32.dll")]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool CloseHandle(IntPtr handle);
    [DllImport("kernel32.dll")]
    private static extern uint GetCurrentThreadId();
    [DllImport("kernel32.dll")]
    private static extern uint GetCurrentProcessId();
    [DllImport("kernel32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool ProcessIdToSessionId(uint processId, out uint sessionId);
    [DllImport("kernel32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool IsProcessInJob(IntPtr process, IntPtr job, [MarshalAs(UnmanagedType.Bool)] out bool result);
    // Runtime-bound native entrypoint documented by Microsoft. If unavailable,
    // the fixture fails; it never creates or falls back to another namespace.
    [DllImport("ntdll.dll", ExactSpelling = true)]
    private static extern int NtOpenDirectoryObject(out IntPtr directory, uint access, ref ObjectAttributes attributes);
    [DllImport("ntdll.dll", ExactSpelling = true)]
    private static extern uint RtlNtStatusToDosError(int status);
    [DllImport("advapi32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool GetKernelObjectSecurity(IntPtr handle, uint information, [Out] byte[] descriptor, uint length, out uint needed);
    [DllImport("advapi32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool SetKernelObjectSecurity(IntPtr handle, uint information, byte[] descriptor);
    [DllImport("user32.dll", SetLastError = true)]
    private static extern IntPtr GetProcessWindowStation();
    [DllImport("user32.dll", SetLastError = true)]
    private static extern IntPtr GetThreadDesktop(uint threadId);
    [DllImport("user32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool GetUserObjectInformationW(IntPtr handle, int index, IntPtr value, uint length, out uint needed);
    [DllImport("user32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern IntPtr OpenWindowStationW(string name, bool inherit, uint access);
    [DllImport("user32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern IntPtr OpenDesktopW(string name, uint flags, bool inherit, uint access);
    [DllImport("user32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool CloseWindowStation(IntPtr handle);
    [DllImport("user32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool CloseDesktop(IntPtr handle);
    [DllImport("user32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool GetUserObjectSecurity(IntPtr handle, ref uint information, [Out] byte[] descriptor, uint length, out uint needed);
    [DllImport("user32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool SetUserObjectSecurity(IntPtr handle, ref uint information, byte[] descriptor);
    [DllImport("advapi32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool ConvertStringSidToSidW(string stringSid, out IntPtr sid);
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern IntPtr LocalFree(IntPtr memory);
    [DllImport("advapi32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool LogonUserW(string user, string domain, IntPtr password, uint logonType, uint logonProvider, out IntPtr token);
    [StructLayout(LayoutKind.Sequential)]
    private struct SecurityCapabilities {
        public IntPtr AppContainerSid;
        public IntPtr Capabilities;
        public uint CapabilityCount;
        public uint Reserved;
    }
    [DllImport("kernelbase.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool CreateAppContainerToken(IntPtr token, ref SecurityCapabilities capabilities, out IntPtr outToken);
    [DllImport("advapi32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool CreateRestrictedToken(IntPtr existing, uint flags, uint disableCount, IntPtr disableSids, uint deleteCount, IntPtr deletePrivs, uint restrictCount, IntPtr restrictSids, out IntPtr newToken);
    [DllImport("advapi32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool ImpersonateLoggedOnUser(IntPtr token);
    [DllImport("advapi32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool RevertToSelf();
    [DllImport("kernel32.dll")]
    private static extern IntPtr GetCurrentProcess();
    [DllImport("ntdll.dll", ExactSpelling = true)]
    private static extern int RtlGetLastNtStatus();

    [StructLayout(LayoutKind.Sequential)]
    private struct IoStatusBlock {
        public IntPtr statusOrPointer;
        public IntPtr information;
    }
    [DllImport("ntdll.dll", ExactSpelling = true)]
    private static extern int NtOpenFile(
        out IntPtr fileHandle, uint desiredAccess, ref ObjectAttributes attributes,
        out IoStatusBlock ioStatus, uint shareAccess, uint openOptions);
    [DllImport("ntdll.dll", ExactSpelling = true)]
    private static extern int NtOpenSymbolicLinkObject(out IntPtr handle, uint access, ref ObjectAttributes attributes);
    [DllImport("advapi32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool SetTokenInformation(IntPtr token, int information, IntPtr buffer, uint length);
    [DllImport("advapi32.dll")]
    private static extern uint GetLengthSid(IntPtr sid);

    private static string RedactSid(SecurityIdentifier sid) {
        if (sid == null) return "null";
        string v = sid.Value;
        if (v.StartsWith("S-1-5-5-", StringComparison.Ordinal)) return "logon_sid";
        if (v.StartsWith("S-1-5-21-", StringComparison.Ordinal)) return "domain_or_local_user";
        return v;
    }

    private static string TryCreateLowBox(IntPtr impToken, IntPtr argToken, ref SecurityCapabilities caps) {
        if (impToken != IntPtr.Zero && !ImpersonateLoggedOnUser(impToken)) {
            return "impErr=" + Marshal.GetLastWin32Error();
        }
        try {
            IntPtr outTok = IntPtr.Zero;
            bool ok = CreateAppContainerToken(argToken, ref caps, out outTok);
            int err = ok ? 0 : Marshal.GetLastWin32Error();
            int st = ok ? 0 : RtlGetLastNtStatus();
            if (outTok != IntPtr.Zero) CloseHandle(outTok);
            return String.Format(CultureInfo.InvariantCulture, "{0}:{1}:0x{2:X8}", ok, err, unchecked((uint)st));
        } finally {
            if (impToken != IntPtr.Zero) RevertToSelf();
        }
    }

    private static string TryLuaVariant(IntPtr hostToken, string[] disableSidStrings, uint extraFlags, string integritySidString, ref SecurityCapabilities caps) {
        var rawSids = new List<IntPtr>();
        IntPtr disableBuf = IntPtr.Zero, restricted = IntPtr.Zero, ilSid = IntPtr.Zero, ilBuf = IntPtr.Zero;
        try {
            uint disableCount = 0;
            if (disableSidStrings != null && disableSidStrings.Length > 0) {
                int stride = Marshal.SizeOf(typeof(SidAndAttributes));
                disableBuf = Marshal.AllocHGlobal(stride * disableSidStrings.Length);
                for (int i = 0; i < disableSidStrings.Length; i++) {
                    IntPtr s = IntPtr.Zero;
                    if (!ConvertStringSidToSidW(disableSidStrings[i], out s))
                        return "sidErr=" + Marshal.GetLastWin32Error();
                    rawSids.Add(s);
                    var entry = new SidAndAttributes { sid = s, attributes = 0 };
                    Marshal.StructureToPtr(entry, IntPtr.Add(disableBuf, i * stride), false);
                }
                disableCount = (uint)disableSidStrings.Length;
            }
            if (!CreateRestrictedToken(hostToken, 0x4 | extraFlags, disableCount, disableBuf, 0, IntPtr.Zero, 0, IntPtr.Zero, out restricted))
                return "crtErr=" + Marshal.GetLastWin32Error();
            if (!String.IsNullOrEmpty(integritySidString)) {
                if (!ConvertStringSidToSidW(integritySidString, out ilSid))
                    return "ilSidErr=" + Marshal.GetLastWin32Error();
                var label = new SidAndAttributes { sid = ilSid, attributes = 0x20 }; // SE_GROUP_INTEGRITY
                uint structSize = (uint)Marshal.SizeOf(typeof(SidAndAttributes));
                uint totalLen = structSize + GetLengthSid(ilSid);
                ilBuf = Marshal.AllocHGlobal((int)totalLen);
                Marshal.StructureToPtr(label, ilBuf, false);
                if (!SetTokenInformation(restricted, 25, ilBuf, totalLen))
                    return "setIlErr=" + Marshal.GetLastWin32Error();
            }
            return TryCreateLowBox(restricted, restricted, ref caps);
        } finally {
            if (ilBuf != IntPtr.Zero) Marshal.FreeHGlobal(ilBuf);
            if (ilSid != IntPtr.Zero) LocalFree(ilSid);
            if (restricted != IntPtr.Zero) CloseHandle(restricted);
            if (disableBuf != IntPtr.Zero) Marshal.FreeHGlobal(disableBuf);
            foreach (IntPtr s in rawSids) LocalFree(s);
        }
    }

    private static string ExtractLabelSummary(byte[] sdBytes) {
        var sd = new RawSecurityDescriptor(sdBytes, 0);
        if (sd.SystemAcl == null || sd.SystemAcl.Count == 0) return "none";
        var parts = new List<string>();
        for (int i = 0; i < sd.SystemAcl.Count && i < 8; i++) {
            GenericAce ace = sd.SystemAcl[i];
            byte[] raw = new byte[ace.BinaryLength];
            ace.GetBinaryForm(raw, 0);
            if (raw.Length >= 16) {
                uint mask = BitConverter.ToUInt32(raw, 4);
                string sidText = new SecurityIdentifier(raw, 8).Value;
                parts.Add(String.Format(CultureInfo.InvariantCulture, "t=0x{0:X2}:f=0x{1:X2}:m=0x{2:X}:{3}", raw[0], raw[1], mask, sidText));
            }
        }
        return parts.Count == 0 ? "empty" : String.Join("|", parts);
    }

    private static string InspectObjectLabel(string ntPath, bool isSymlink) {
        IntPtr text = Marshal.StringToHGlobalUni(ntPath), unicode = IntPtr.Zero, handle = IntPtr.Zero;
        try {
            var value = new UnicodeString {
                length = checked((ushort)(ntPath.Length * 2)),
                maximumLength = checked((ushort)(ntPath.Length * 2 + 2)),
                buffer = text
            };
            unicode = Marshal.AllocHGlobal(Marshal.SizeOf(typeof(UnicodeString)));
            Marshal.StructureToPtr(value, unicode, false);
            var attrs = new ObjectAttributes {
                length = (uint)Marshal.SizeOf(typeof(ObjectAttributes)),
                objectName = unicode
            };
            int st = isSymlink
                ? NtOpenSymbolicLinkObject(out handle, 0x00020001, ref attrs)
                : NtOpenDirectoryObject(out handle, 0x00020001, ref attrs);
            if (st != 0) return String.Format(CultureInfo.InvariantCulture, "open=0x{0:X8}", unchecked((uint)st));
            uint needed = 0;
            GetKernelObjectSecurity(handle, 0x10, null, 0, out needed); // LABEL_SECURITY_INFORMATION
            if (needed < 20 || needed > 65536) return "lblSize=" + needed;
            byte[] sdBytes = new byte[needed];
            if (!GetKernelObjectSecurity(handle, 0x10, sdBytes, needed, out needed))
                return "lblErr=" + Marshal.GetLastWin32Error();
            return ExtractLabelSummary(sdBytes);
        } finally {
            if (handle != IntPtr.Zero) CloseHandle(handle);
            if (unicode != IntPtr.Zero) Marshal.FreeHGlobal(unicode);
            Marshal.FreeHGlobal(text);
        }
    }

    private static string InspectGuiLabel(IntPtr handle) {
        uint info = 0x10, needed = 0;
        GetUserObjectSecurity(handle, ref info, null, 0, out needed);
        if (needed < 20 || needed > 65536) return "lblSize=" + needed;
        byte[] sdBytes = new byte[needed];
        if (!GetUserObjectSecurity(handle, ref info, sdBytes, needed, out needed))
            return "lblErr=" + Marshal.GetLastWin32Error();
        return ExtractLabelSummary(sdBytes);
    }

    public static string ProbeHostLowBox(string user, string domain, SecureString password) {
        IntPtr pkgSid = IntPtr.Zero;
        if (!ConvertStringSidToSidW("S-1-15-2-1-2-3-4-5-6-7", out pkgSid))
            return "sid_err=" + Marshal.GetLastWin32Error();
        try {
            var caps = new SecurityCapabilities { AppContainerSid = pkgSid, Capabilities = IntPtr.Zero, CapabilityCount = 0, Reserved = 0 };
            var rows = new List<string>();
            IntPtr userToken = IntPtr.Zero, hostToken = IntPtr.Zero;
            IntPtr clear = Marshal.SecureStringToGlobalAllocUnicode(password);
            try {
                bool haveHost = OpenProcessToken(GetCurrentProcess(), 0x000F01FF, out hostToken);
                bool haveFix = LogonUserW(user, domain, clear, 2, 0, out userToken);
                if (haveHost) {
                    uint ulen = 0, llen = 0;
                    IntPtr ubuf = ReadTokenInformation(hostToken, 1, out ulen);
                    string hostUserSid = null;
                    try { hostUserSid = new SecurityIdentifier(Marshal.ReadIntPtr(ubuf)).Value; } finally { Marshal.FreeHGlobal(ubuf); }
                    IntPtr lbuf = ReadTokenInformation(hostToken, 28, out llen);
                    string hostLogonSid = null;
                    try {
                        var lg = (TokenGroupsOne)Marshal.PtrToStructure(lbuf, typeof(TokenGroupsOne));
                        if (lg.count >= 1) hostLogonSid = new SecurityIdentifier(lg.group.sid).Value;
                    } finally { Marshal.FreeHGlobal(lbuf); }

                    rows.Add("lua_high=" + TryLuaVariant(hostToken, null, 0, null, ref caps));
                    rows.Add("lua_medium=" + TryLuaVariant(hostToken, null, 0, "S-1-16-8192", ref caps));
                    rows.Add("lua_low=" + TryLuaVariant(hostToken, null, 0, "S-1-16-4096", ref caps));
                    rows.Add("lua_no_user_and_logon=" + TryLuaVariant(hostToken, new[] { hostUserSid, hostLogonSid }, 0, null, ref caps));
                    if (haveFix) {
                        rows.Add("fix_on_fix=" + TryCreateLowBox(userToken, userToken, ref caps));
                        // Also test lua_medium impersonating while creating LowBox on userToken
                        IntPtr luaMed = IntPtr.Zero, ilSid = IntPtr.Zero, ilBuf = IntPtr.Zero;
                        try {
                            if (CreateRestrictedToken(hostToken, 0x4, 0, IntPtr.Zero, 0, IntPtr.Zero, 0, IntPtr.Zero, out luaMed) &&
                                ConvertStringSidToSidW("S-1-16-8192", out ilSid)) {
                                var label = new SidAndAttributes { sid = ilSid, attributes = 0x20 };
                                uint structSize = (uint)Marshal.SizeOf(typeof(SidAndAttributes));
                                uint totalLen = structSize + GetLengthSid(ilSid);
                                ilBuf = Marshal.AllocHGlobal((int)totalLen);
                                Marshal.StructureToPtr(label, ilBuf, false);
                                if (SetTokenInformation(luaMed, 25, ilBuf, totalLen)) {
                                    rows.Add("luamed_on_fix=" + TryCreateLowBox(luaMed, userToken, ref caps));
                                } else {
                                    rows.Add("luamed_on_fix=setIlErr=" + Marshal.GetLastWin32Error());
                                }
                            }
                        } finally {
                            if (ilBuf != IntPtr.Zero) Marshal.FreeHGlobal(ilBuf);
                            if (ilSid != IntPtr.Zero) LocalFree(ilSid);
                            if (luaMed != IntPtr.Zero) CloseHandle(luaMed);
                        }
                    }
                }
                uint sess = CurrentInteractiveSession();
                string sp = "\\Sessions\\" + sess.ToString(CultureInfo.InvariantCulture);
                rows.Add("lbl_sess=" + InspectObjectLabel(sp, false));
                rows.Add("lbl_win=" + InspectObjectLabel(sp + "\\Windows", false));
                rows.Add("lbl_ws=" + InspectObjectLabel(sp + "\\Windows\\WindowStations", false));
                rows.Add("lbl_bno=" + InspectObjectLabel(sp + "\\BaseNamedObjects", false));
                rows.Add("lbl_ac=" + InspectObjectLabel(sp + "\\AppContainerNamedObjects", false));
                rows.Add("lbl_dos=" + InspectObjectLabel(sp + "\\DosDevices", false));
                rows.Add("lbl_bnolinks=" + InspectObjectLabel("\\Sessions\\BNOLINKS", false));
                rows.Add("lbl_bnolinks_s=" + InspectObjectLabel("\\Sessions\\BNOLINKS\\" + sess.ToString(CultureInfo.InvariantCulture), true));
                rows.Add("lbl_rpc=" + InspectObjectLabel("\\RPC Control", false));
                rows.Add("lbl_gbno=" + InspectObjectLabel("\\BaseNamedObjects", false));
                rows.Add("lbl_winsta0=" + InspectGuiLabel(GetProcessWindowStation()));
                rows.Add("lbl_desktop=" + InspectGuiLabel(GetThreadDesktop(GetCurrentThreadId())));
                rows.Add("cdb_exists=" + System.IO.File.Exists("C:\\Program Files (x86)\\Windows Kits\\10\\Debuggers\\x64\\cdb.exe"));
            } finally {
                Marshal.ZeroFreeGlobalAllocUnicode(clear);
                if (userToken != IntPtr.Zero) CloseHandle(userToken);
                if (hostToken != IntPtr.Zero) CloseHandle(hostToken);
            }
            return String.Join("; ", rows);
        } finally {
            LocalFree(pkgSid);
        }
    }

    private static string ObjectName(IntPtr handle) {
        if (handle == IntPtr.Zero) throw new Win32Exception(Marshal.GetLastWin32Error(), "Current GUI object unavailable");
        uint needed;
        GetUserObjectInformationW(handle, 2, IntPtr.Zero, 0, out needed); // UOI_NAME
        if (needed < 2 || needed > 65536) throw new InvalidOperationException("Invalid GUI object name size");
        IntPtr buffer = Marshal.AllocHGlobal((int)needed);
        try {
            if (!GetUserObjectInformationW(handle, 2, buffer, needed, out needed))
                throw new Win32Exception(Marshal.GetLastWin32Error(), "GUI object name unavailable");
            return Marshal.PtrToStringUni(buffer);
        } finally { Marshal.FreeHGlobal(buffer); }
    }

    private static byte[] ReadDacl(IntPtr handle) {
        uint information = 4, needed; // DACL_SECURITY_INFORMATION only.
        GetUserObjectSecurity(handle, ref information, null, 0, out needed);
        if (needed < 20 || needed > 1048576) throw new InvalidOperationException("Invalid GUI security descriptor size");
        byte[] descriptor = new byte[needed];
        if (!GetUserObjectSecurity(handle, ref information, descriptor, needed, out needed))
            throw new Win32Exception(Marshal.GetLastWin32Error(), "Cannot read GUI DACL");
        return descriptor;
    }

    private static byte[] AclBytes(byte[] descriptor) {
        RawAcl acl = new RawSecurityDescriptor(descriptor, 0).DiscretionaryAcl;
        if (acl == null) throw new InvalidOperationException("An object has an unrestricted NULL DACL; fixture refused");
        byte[] bytes = new byte[acl.BinaryLength];
        acl.GetBinaryForm(bytes, 0);
        return bytes;
    }

    private static void WriteDacl(IntPtr handle, byte[] descriptor) {
        uint information = 4;
        if (!SetUserObjectSecurity(handle, ref information, descriptor))
            throw new Win32Exception(Marshal.GetLastWin32Error(), "Cannot write GUI DACL");
    }

    private static byte[] WithFixtureAce(byte[] original, SecurityIdentifier sid, int access) {
        return WithFixtureAce(original, sid, access, AceFlags.None);
    }

    private static byte[] WithFixtureAce(byte[] original, SecurityIdentifier sid, int access, AceFlags flags) {
        var descriptor = new RawSecurityDescriptor(original, 0);
        RawAcl acl = descriptor.DiscretionaryAcl;
        if (acl == null) throw new InvalidOperationException("Cannot safely extend a NULL DACL");
        int insertion = acl.Count;
        for (int index = 0; index < acl.Count; index++) {
            if ((acl[index].AceFlags & AceFlags.Inherited) != 0) { insertion = index; break; }
        }
        // Scoped ACE for this newly created SID only. Do not change owner,
        // SACL, existing principals, or other desktops.
        acl.InsertAce(insertion, new CommonAce(flags, AceQualifier.AccessAllowed, access, sid, false, null));
        byte[] updated = new byte[descriptor.BinaryLength];
        descriptor.GetBinaryForm(updated, 0);
        return updated;
    }

    private static IntPtr ReadTokenInformation(IntPtr token, int information, out uint length) {
        GetTokenInformation(token, information, IntPtr.Zero, 0, out length);
        if (length < 4 || length > 16384) throw new InvalidOperationException("Invalid child token information size");
        IntPtr buffer = Marshal.AllocHGlobal((int)length);
        try {
            if (!GetTokenInformation(token, information, buffer, length, out length))
                throw new Win32Exception(Marshal.GetLastWin32Error(), "Cannot inspect suspended child token");
            return buffer;
        } catch { Marshal.FreeHGlobal(buffer); throw; }
    }

    private static uint TokenDword(IntPtr token, int information) {
        uint length;
        IntPtr buffer = ReadTokenInformation(token, information, out length);
        try {
            if (length != 4) throw new InvalidOperationException("Unexpected child token DWORD size");
            return unchecked((uint)Marshal.ReadInt32(buffer));
        } finally { Marshal.FreeHGlobal(buffer); }
    }

    public sealed class ChildLaunchEvidence {
        public string Purpose { get; private set; }
        public uint ProcessId { get; internal set; }
        public bool StartedSuspended { get; internal set; }
        public bool ChildInJob { get; internal set; }
        public bool TokenUserMatches { get; internal set; }
        public bool StandardToken { get; internal set; }
        public bool SessionMatches { get; internal set; }
        public string LogonSid { get; internal set; }
        public bool NamespaceLogonAccessGranted { get; internal set; }
        public bool AppContainerNamespaceLogonAccessGranted { get; internal set; }
        public bool WindowStationsNamespaceLogonAccessGranted { get; internal set; }
        public bool GuiLogonAccessGranted { get; internal set; }
        public uint ResumePreviousCount { get; internal set; }
        public bool Resumed { get; internal set; }
        public bool Exited { get; internal set; }
        public bool SuspendedChildCleanupAttempted { get; internal set; }
        public ChildLaunchEvidence(string purpose) {
            if (purpose != "lifecycle" && purpose != "failure_diagnostics" && purpose != "lowbox_trace")
                throw new ArgumentException("Unexpected fixture child purpose");
            Purpose = purpose;
        }
    }

    private static SecurityIdentifier ChildLogonSid(ProcessInfo info, string fixtureSid,
                                                     uint session, ChildLaunchEvidence evidence) {
        IntPtr token;
        if (!OpenProcessToken(info.process, 8, out token)) // TOKEN_QUERY only, using our returned handle.
            throw new Win32Exception(Marshal.GetLastWin32Error(), "Cannot query suspended fixture child token");
        try {
            uint length;
            IntPtr user = ReadTokenInformation(token, 1, out length); // TokenUser.
            try {
                if (length < (uint)Marshal.SizeOf(typeof(SidAndAttributes)))
                    throw new InvalidOperationException("Invalid suspended child user SID");
                evidence.TokenUserMatches = new SecurityIdentifier(Marshal.ReadIntPtr(user)).Equals(new SecurityIdentifier(fixtureSid));
            } finally { Marshal.FreeHGlobal(user); }
            evidence.StandardToken = TokenDword(token, 20) == 0; // TokenElevation.
            uint processSession;
            if (!ProcessIdToSessionId(info.pid, out processSession))
                throw new Win32Exception(Marshal.GetLastWin32Error(), "Cannot query suspended child session");
            evidence.SessionMatches = session > 0 && session != UInt32.MaxValue &&
                TokenDword(token, 12) == session && processSession == session;
            if (!evidence.TokenUserMatches || !evidence.StandardToken || !evidence.SessionMatches)
                throw new InvalidOperationException("Suspended child identity is not the standard fixture account in the leased session");
            IntPtr groups = ReadTokenInformation(token, 28, out length); // TokenLogonSid.
            try {
                if (length < (uint)Marshal.SizeOf(typeof(TokenGroupsOne)))
                    throw new InvalidOperationException("Invalid suspended child logon SID buffer");
                var value = (TokenGroupsOne)Marshal.PtrToStructure(groups, typeof(TokenGroupsOne));
                if (value.count != 1 || (value.group.attributes & 0xC0000000) != 0xC0000000)
                    throw new InvalidOperationException("Expected exactly one child logon-session SID");
                var sid = new SecurityIdentifier(value.group.sid);
                if (!System.Text.RegularExpressions.Regex.IsMatch(sid.Value, @"^S-1-5-5-[0-9]+-[0-9]+$"))
                    throw new InvalidOperationException("Unexpected child logon-session SID shape");
                evidence.LogonSid = sid.Value;
                return sid;
            } finally { Marshal.FreeHGlobal(groups); }
        } finally { CloseHandle(token); }
    }

    private static uint CurrentInteractiveSession() {
        uint session;
        if (!ProcessIdToSessionId(GetCurrentProcessId(), out session))
            throw new Win32Exception(Marshal.GetLastWin32Error(), "Cannot identify fixture host session");
        if (session == 0 || session == UInt32.MaxValue)
            throw new InvalidOperationException("Fixture requires a positive interactive session");
        IntPtr station = GetProcessWindowStation();
        if (!String.Equals(ObjectName(station), "WinSta0", StringComparison.OrdinalIgnoreCase))
            throw new InvalidOperationException("Fixture requires the interactive WinSta0 window station");
        // USEROBJECTFLAGS is three DWORDs; WSF_VISIBLE is bit 0 of dwFlags.
        IntPtr flags = Marshal.AllocHGlobal(12);
        try {
            uint needed;
            if (!GetUserObjectInformationW(station, 1, flags, 12, out needed))
                throw new Win32Exception(Marshal.GetLastWin32Error(), "Cannot inspect fixture window station flags");
            if (needed != 12 || (Marshal.ReadInt32(flags, 8) & 1) == 0)
                throw new InvalidOperationException("Fixture requires a visible interactive window station");
        } finally { Marshal.FreeHGlobal(flags); }
        return session;
    }

    private static IntPtr OpenSessionNamespace(uint session, string relativeDirectory) {
        if (session == 0 || session == UInt32.MaxValue)
            throw new InvalidOperationException("Invalid fixture namespace session");
        bool isNamedPipe = relativeDirectory == "NamedPipe\\AppContainerNamedObjects";
        if (!isNamedPipe &&
            relativeDirectory != "" &&
            relativeDirectory != "BaseNamedObjects" &&
            relativeDirectory != "BaseNamedObjects\\Restricted" &&
            relativeDirectory != "AppContainerNamedObjects" &&
            relativeDirectory != "Windows\\WindowStations" &&
            relativeDirectory != "DosDevices")
            throw new ArgumentException("Unsupported session namespace directory");
        // The path is derived only from the verified current session and a fixed
        // allowlist. There is no caller-supplied path, Global fallback, or creation route.
        string name = isNamedPipe
            ? "\\Device\\NamedPipe\\Sessions\\" + session.ToString(CultureInfo.InvariantCulture) + "\\AppContainerNamedObjects"
            : (relativeDirectory.Length == 0
                ? "\\Sessions\\" + session.ToString(CultureInfo.InvariantCulture)
                : "\\Sessions\\" + session.ToString(CultureInfo.InvariantCulture) + "\\" + relativeDirectory);
        IntPtr text = Marshal.StringToHGlobalUni(name), unicode = IntPtr.Zero;
        try {
            var value = new UnicodeString();
            value.length = checked((ushort)(name.Length * 2));
            value.maximumLength = checked((ushort)(value.length + 2));
            value.buffer = text;
            unicode = Marshal.AllocHGlobal(Marshal.SizeOf(typeof(UnicodeString)));
            Marshal.StructureToPtr(value, unicode, false);
            var attributes = new ObjectAttributes();
            attributes.length = (uint)Marshal.SizeOf(typeof(ObjectAttributes));
            attributes.objectName = unicode;
            attributes.attributes = isNamedPipe ? 0x40u : 0u; // OBJ_CASE_INSENSITIVE for NPFS only
            IntPtr handle;
            int status;
            if (isNamedPipe) {
                IoStatusBlock ioStatus;
                status = NtOpenFile(out handle, 0x00060000, ref attributes, out ioStatus, 7, 0); // READ_CONTROL | WRITE_DAC
            } else {
                status = NtOpenDirectoryObject(out handle, 0x00060000, ref attributes); // READ_CONTROL | WRITE_DAC
            }
            if (status != 0) {
                if (handle != IntPtr.Zero) CloseHandle(handle);
                throw new Win32Exception(unchecked((int)RtlNtStatusToDosError(status)),
                    String.Format(CultureInfo.InvariantCulture, "Cannot open {0} DACL (0x{1:X8})", name, unchecked((uint)status)));
            }
            if (handle == IntPtr.Zero) throw new InvalidOperationException("Session namespace handle is invalid");
            return handle;
        } finally {
            if (unicode != IntPtr.Zero) Marshal.FreeHGlobal(unicode);
            Marshal.FreeHGlobal(text);
        }
    }

    private static byte[] ReadNamespaceDacl(IntPtr handle) {
        uint needed;
        bool read = GetKernelObjectSecurity(handle, 4, null, 0, out needed);
        int error = Marshal.GetLastWin32Error();
        if (!read && error != 122) throw new Win32Exception(error, "Cannot size session namespace DACL");
        if (needed < 20 || needed > 1048576) throw new InvalidOperationException("Invalid namespace security descriptor size");
        byte[] descriptor = new byte[needed];
        if (!GetKernelObjectSecurity(handle, 4, descriptor, needed, out needed))
            throw new Win32Exception(Marshal.GetLastWin32Error(), "Cannot read session namespace DACL");
        return descriptor;
    }

    private static void WriteNamespaceDacl(IntPtr handle, byte[] descriptor) {
        if (!SetKernelObjectSecurity(handle, 4, descriptor)) // DACL_SECURITY_INFORMATION only.
            throw new Win32Exception(Marshal.GetLastWin32Error(), "Cannot write session namespace DACL");
    }

    private static byte[] NativeDaclBytes(byte[] descriptor) {
        // SECURITY_DESCRIPTOR_RELATIVE stores Control at +2 and the DACL's
        // byte offset at +16. Compare the native ACL image, including its header
        // and slack bytes; RawAcl serialization can normalize those bytes.
        if (descriptor == null || descriptor.Length < 20 ||
            (BitConverter.ToUInt16(descriptor, 2) & 0x8004) != 0x8004) // SELF_RELATIVE | DACL_PRESENT
            throw new InvalidOperationException("Invalid self-relative namespace DACL descriptor");
        uint offset = BitConverter.ToUInt32(descriptor, 16);
        if (offset < 20 || offset > (uint)(descriptor.Length - 8))
            throw new InvalidOperationException("Missing or invalid namespace DACL offset");
        int start = (int)offset;
        ushort size = BitConverter.ToUInt16(descriptor, start + 2); // ACL.AclSize
        if (size < 8 || size > descriptor.Length - start)
            throw new InvalidOperationException("Invalid native namespace DACL size");
        byte[] bytes = new byte[size];
        Buffer.BlockCopy(descriptor, start, bytes, 0, size);
        return bytes;
    }

    private static void VerifyNamespaceDacl(IntPtr handle, byte[] expectedDescriptor) {
        byte[] expected = NativeDaclBytes(expectedDescriptor), actual = NativeDaclBytes(ReadNamespaceDacl(handle));
        if (expected.Length != actual.Length) throw new InvalidOperationException("Session namespace DACL size differs");
        for (int index = 0; index < expected.Length; index++)
            if (expected[index] != actual[index]) throw new InvalidOperationException("Session namespace DACL differs");
    }

    public sealed class NamespaceLease : IDisposable {
        private IntPtr directory;
        private byte[] original, applied;
        private SecurityIdentifier fixtureSid;
        private readonly List<string> logonSids = new List<string>();
        private readonly int fixtureUserMask;
        private readonly int leaseAccessMask;
        private readonly bool grantInheritAll;
        private readonly AceFlags baseAceFlags;
        private bool changed;
        public uint SessionId { get; private set; }
        public string DirectoryName { get; private set; }
        public bool Granted { get; private set; }
        public bool Restored { get; private set; }
        public string[] GrantedLogonSids { get { return logonSids.ToArray(); } }
        public string[] OriginalLogonAceMasks { get; private set; }
        public string[] OriginalDaclSummary { get; private set; }
        // Mirrors Windows csrss.exe native session directory DACL entries:
        // - interactive user SID: 0x000F000F:flags=0x00 (DIRECTORY_ALL_ACCESS)
        // - logon SID: 0x0002000F:flags=0x00 + 0x10000000:flags=0x0B (InheritOnly)
        public const int AccessMask = 0x0002000F;
        public const int DirectoryAllAccessMask = 0x000F000F;
        public const int FileAllAccessMask = 0x001F01FF;
        public const int InheritAllAccessMask = 0x10000000;
        public const AceFlags InheritOnlyAllFlags = AceFlags.ObjectInherit | AceFlags.ContainerInherit | AceFlags.InheritOnly;
        public const AceFlags ContainerObjectInheritFlags = AceFlags.ObjectInherit | AceFlags.ContainerInherit;
        // Read/traverse-only mask for \Sessions\<N> root directory.
        public const int ReadTraverseAccessMask = 0x00020003;

        private static string RedactSidCategory(SecurityIdentifier sid) {
            if (sid == null) return "null";
            string v = sid.Value;
            if (v.StartsWith("S-1-5-5-", StringComparison.Ordinal)) return "logon_sid";
            if (v.StartsWith("S-1-5-21-", StringComparison.Ordinal)) return "domain_or_local_user";
            return v;
        }

        private static string[] ExtractLogonAceMasks(byte[] descriptor) {
            var masks = new List<string>();
            RawAcl acl = new RawSecurityDescriptor(descriptor, 0).DiscretionaryAcl;
            if (acl != null) {
                for (int index = 0; index < acl.Count; index++) {
                    var ace = acl[index] as CommonAce;
                    if (ace != null && ace.AceQualifier == AceQualifier.AccessAllowed &&
                        ace.SecurityIdentifier != null &&
                        ace.SecurityIdentifier.Value.StartsWith("S-1-5-5-", StringComparison.Ordinal)) {
                        masks.Add(String.Format(CultureInfo.InvariantCulture, "0x{0:X8}:flags=0x{1:X2}", unchecked((uint)ace.AccessMask), (byte)ace.AceFlags));
                    }
                }
            }
            return masks.ToArray();
        }

        private static string[] ExtractDaclSummary(byte[] descriptor) {
            var rows = new List<string>();
            RawAcl acl = new RawSecurityDescriptor(descriptor, 0).DiscretionaryAcl;
            if (acl != null) {
                for (int index = 0; index < acl.Count && index < 32; index++) {
                    var ace = acl[index] as CommonAce;
                    if (ace != null) {
                        rows.Add(String.Format(
                            CultureInfo.InvariantCulture,
                            "{0}:{1}:0x{2:X8}:flags=0x{3:X2}",
                            ace.AceQualifier == AceQualifier.AccessAllowed ? "A" : "D",
                            RedactSidCategory(ace.SecurityIdentifier),
                            unchecked((uint)ace.AccessMask),
                            (byte)ace.AceFlags));
                    }
                }
            }
            return rows.ToArray();
        }

        internal NamespaceLease(string sid, string relativeDirectory, int userMask, int logonMask, bool inheritAll, AceFlags baseFlags) {
            fixtureSid = new SecurityIdentifier(sid);
            fixtureUserMask = userMask;
            leaseAccessMask = logonMask;
            grantInheritAll = inheritAll;
            baseAceFlags = baseFlags;
            SessionId = CurrentInteractiveSession();
            DirectoryName = relativeDirectory == "NamedPipe\\AppContainerNamedObjects"
                ? "\\Device\\NamedPipe\\Sessions\\" + SessionId.ToString(CultureInfo.InvariantCulture) + "\\AppContainerNamedObjects"
                : (relativeDirectory.Length == 0
                    ? "\\Sessions\\" + SessionId.ToString(CultureInfo.InvariantCulture)
                    : "\\Sessions\\" + SessionId.ToString(CultureInfo.InvariantCulture) + "\\" + relativeDirectory);
            directory = OpenSessionNamespace(SessionId, relativeDirectory);
            try {
                original = ReadNamespaceDacl(directory);
                NativeDaclBytes(original); // Refuse a missing or unrestricted NULL DACL.
                OriginalLogonAceMasks = ExtractLogonAceMasks(original);
                OriginalDaclSummary = ExtractDaclSummary(original);
                Restored = true; // No mutation until Apply, after the caller owns this lease.
            } catch {
                CloseHandle(directory);
                directory = IntPtr.Zero;
                throw;
            }
        }

        private byte[] WithLeaseAces(byte[] baseline, SecurityIdentifier sid, int mask) {
            byte[] updated = WithFixtureAce(baseline, sid, mask, baseAceFlags);
            if (grantInheritAll) {
                updated = WithFixtureAce(updated, sid, InheritAllAccessMask, InheritOnlyAllFlags);
            }
            return updated;
        }

        public void Apply() {
            if (directory == IntPtr.Zero) throw new ObjectDisposedException("NamespaceLease");
            if (changed || Granted) throw new InvalidOperationException("Namespace lease cannot be applied twice");
            byte[] updated = WithLeaseAces(original, fixtureSid, fixtureUserMask);
            changed = true; // Even a failed write must attempt restoration.
            Restored = false;
            WriteNamespaceDacl(directory, updated);
            VerifyNamespaceDacl(directory, updated);
            applied = updated;
            Granted = true;
        }

        internal void AddLogonSid(SecurityIdentifier sid) {
            if (!Granted || directory == IntPtr.Zero) throw new InvalidOperationException("Namespace lease is not active");
            if (logonSids.Contains(sid.Value)) return;
            VerifyNamespaceDacl(directory, applied);
            byte[] updated = WithLeaseAces(applied, sid, leaseAccessMask);
            WriteNamespaceDacl(directory, updated);
            VerifyNamespaceDacl(directory, updated);
            applied = updated;
            logonSids.Add(sid.Value);
        }

        public void Dispose() {
            try {
                if (changed) {
                    WriteNamespaceDacl(directory, original);
                    VerifyNamespaceDacl(directory, original);
                    changed = false;
                    Restored = true;
                }
            } finally {
                if (directory != IntPtr.Zero) { CloseHandle(directory); directory = IntPtr.Zero; }
            }
        }
    }

    public static NamespaceLease OpenSessionRootLease(string fixtureSid) {
        return new NamespaceLease(fixtureSid, "", NamespaceLease.ReadTraverseAccessMask, NamespaceLease.ReadTraverseAccessMask, false, AceFlags.None);
    }

    public static NamespaceLease OpenNamespaceLease(string fixtureSid) {
        return new NamespaceLease(fixtureSid, "BaseNamedObjects", NamespaceLease.DirectoryAllAccessMask, NamespaceLease.AccessMask, true, AceFlags.None);
    }

    public static NamespaceLease OpenRestrictedNamespaceLease(string fixtureSid) {
        return new NamespaceLease(fixtureSid, "BaseNamedObjects\\Restricted", NamespaceLease.AccessMask, NamespaceLease.AccessMask, false, AceFlags.None);
    }

    public static NamespaceLease OpenAppContainerNamespaceLease(string fixtureSid) {
        return new NamespaceLease(fixtureSid, "AppContainerNamedObjects", NamespaceLease.DirectoryAllAccessMask, NamespaceLease.AccessMask, true, AceFlags.None);
    }

    public static NamespaceLease OpenWindowStationsNamespaceLease(string fixtureSid) {
        return new NamespaceLease(fixtureSid, "Windows\\WindowStations", NamespaceLease.AccessMask, NamespaceLease.AccessMask, false, AceFlags.None);
    }

    public static NamespaceLease OpenDosDevicesNamespaceLease(string fixtureSid) {
        return new NamespaceLease(fixtureSid, "DosDevices", NamespaceLease.AccessMask, NamespaceLease.AccessMask, false, AceFlags.None);
    }

    public static NamespaceLease OpenNamedPipeAppContainerLease(string fixtureSid) {
        return new NamespaceLease(fixtureSid, "NamedPipe\\AppContainerNamedObjects", NamespaceLease.FileAllAccessMask, NamespaceLease.FileAllAccessMask, false, NamespaceLease.ContainerObjectInheritFlags);
    }

    public sealed class DesktopLease : IDisposable {
        private IntPtr station, desktop;
        private byte[] stationBefore, desktopBefore, stationApplied, desktopApplied;
        private readonly List<string> logonSids = new List<string>();
        private bool stationChanged, desktopChanged;
        public string DesktopName { get; private set; }
        public bool StationRestored { get; private set; }
        public bool DesktopRestored { get; private set; }
        public string[] GrantedLogonSids { get { return logonSids.ToArray(); } }
        // Normal interactive-object rights for this disposable SID only.
        // Chromium clones these DACLs when creating its restricted sandbox
        // station/desktop and needs CREATEDESKTOP, WRITE_DAC and WRITE_OWNER
        // on those new objects. Do not disable the browser sandbox instead.
        // Original host ACLs are restored and byte-verified in finally.
        public const int StationAccessMask = 0x000F037F;
        public const int DesktopAccessMask = 0x000F01FF;

        internal DesktopLease(string fixtureSid) {
            var sid = new SecurityIdentifier(fixtureSid);
            string stationName = ObjectName(GetProcessWindowStation());
            string desktopName = ObjectName(GetThreadDesktop(GetCurrentThreadId()));
            DesktopName = stationName + "\\" + desktopName;
            try {
                station = OpenWindowStationW(stationName, false, 0x00060000); // READ_CONTROL | WRITE_DAC
                if (station == IntPtr.Zero) throw new Win32Exception(Marshal.GetLastWin32Error(), "Cannot open fixture window station DACL");
                // OpenDesktop requires READ/WRITEOBJECTS with standard rights.
                desktop = OpenDesktopW(desktopName, 0, false, 0x00060081);
                if (desktop == IntPtr.Zero) throw new Win32Exception(Marshal.GetLastWin32Error(), "Cannot open fixture desktop DACL");
                stationBefore = ReadDacl(station);
                desktopBefore = ReadDacl(desktop);
                NativeDaclBytes(stationBefore);
                NativeDaclBytes(desktopBefore);
                stationApplied = WithFixtureAce(stationBefore, sid, StationAccessMask);
                stationChanged = true;
                WriteDacl(station, stationApplied);
                VerifyDacl(station, stationApplied);
                desktopApplied = WithFixtureAce(desktopBefore, sid, DesktopAccessMask);
                desktopChanged = true;
                WriteDacl(desktop, desktopApplied);
                VerifyDacl(desktop, desktopApplied);
            } catch {
                Dispose();
                throw;
            }
        }

        private static void VerifyDacl(IntPtr handle, byte[] descriptor) {
            byte[] expected = NativeDaclBytes(descriptor), actual = NativeDaclBytes(ReadDacl(handle));
            if (expected.Length != actual.Length) throw new InvalidOperationException("Restored GUI DACL size differs");
            for (int index = 0; index < expected.Length; index++)
                if (expected[index] != actual[index]) throw new InvalidOperationException("Restored GUI DACL differs");
        }

        private static void Restore(IntPtr handle, byte[] original) {
            WriteDacl(handle, original);
            VerifyDacl(handle, original);
        }

        internal void AddLogonSid(SecurityIdentifier sid) {
            if (!stationChanged || !desktopChanged || station == IntPtr.Zero || desktop == IntPtr.Zero)
                throw new InvalidOperationException("GUI lease is not active");
            if (logonSids.Contains(sid.Value)) return;
            VerifyDacl(station, stationApplied);
            VerifyDacl(desktop, desktopApplied);
            byte[] nextStation = WithFixtureAce(stationApplied, sid, StationAccessMask);
            byte[] nextDesktop = WithFixtureAce(desktopApplied, sid, DesktopAccessMask);
            WriteDacl(station, nextStation);
            VerifyDacl(station, nextStation);
            WriteDacl(desktop, nextDesktop);
            VerifyDacl(desktop, nextDesktop);
            stationApplied = nextStation;
            desktopApplied = nextDesktop;
            logonSids.Add(sid.Value);
        }

        public void Dispose() {
            Exception failure = null;
            try {
                if (desktopChanged) {
                    try { Restore(desktop, desktopBefore); desktopChanged = false; DesktopRestored = true; }
                    catch (Exception error) { failure = error; }
                }
                if (stationChanged) {
                    try { Restore(station, stationBefore); stationChanged = false; StationRestored = true; }
                    catch (Exception error) { failure = failure == null ? error : new AggregateException(failure, error); }
                }
            } finally {
                if (desktop != IntPtr.Zero) { CloseDesktop(desktop); desktop = IntPtr.Zero; }
                if (station != IntPtr.Zero) { CloseWindowStation(station); station = IntPtr.Zero; }
            }
            if (failure != null) throw new InvalidOperationException("Original fixture GUI DACL restoration failed", failure);
        }
    }

    public static DesktopLease GrantDesktop(string fixtureSid) { return new DesktopLease(fixtureSid); }

    private static void StopOrchestrator(ProcessInfo info, ChildLaunchEvidence evidence) {
        if (WaitForSingleObject(info.process, 0) != 0) {
            bool stopped = TerminateProcess(info.process, 1);
            int error = Marshal.GetLastWin32Error();
            if (!stopped && WaitForSingleObject(info.process, 0) != 0)
                throw new Win32Exception(error, "Cannot stop owned fixture orchestrator");
            if (WaitForSingleObject(info.process, 10000) != 0)
                throw new TimeoutException("Owned fixture orchestrator cleanup could not be confirmed");
        }
        evidence.Exited = true;
    }

    public static uint Run(string user, string domain, SecureString password,
                           string executable, string arguments, string directory,
                           DesktopLease gui, NamespaceLease space, NamespaceLease appContainerSpace,
                           NamespaceLease windowStationsSpace, NamespaceLease sessionRootSpace,
                           NamespaceLease restrictedSpace, NamespaceLease dosDevicesSpace,
                           NamespaceLease namedPipeSpace,
                           string fixtureSid, ChildLaunchEvidence evidence, uint timeout) {
        if (gui == null || space == null || appContainerSpace == null || windowStationsSpace == null ||
            evidence == null || CurrentInteractiveSession() != space.SessionId ||
            appContainerSpace.SessionId != space.SessionId ||
            windowStationsSpace.SessionId != space.SessionId ||
            (sessionRootSpace != null && sessionRootSpace.SessionId != space.SessionId) ||
            (restrictedSpace != null && restrictedSpace.SessionId != space.SessionId) ||
            (dosDevicesSpace != null && dosDevicesSpace.SessionId != space.SessionId) ||
            (namedPipeSpace != null && namedPipeSpace.SessionId != space.SessionId))
            throw new InvalidOperationException("Active fixture object leases are required before logon");
        var startup = new StartupInfo();
        startup.cb = (uint)Marshal.SizeOf(typeof(StartupInfo));
        startup.desktop = gui.DesktopName;
        var command = new StringBuilder("\"" + executable + "\" " + arguments);
        ProcessInfo info = new ProcessInfo();
        bool created = false;
        try {
            IntPtr clear = Marshal.SecureStringToGlobalAllocUnicode(password);
            try {
                if (!CreateProcessWithLogonW(user, domain, clear, 1, executable, command, 4, // CREATE_SUSPENDED.
                                             IntPtr.Zero, directory, ref startup, out info))
                    throw new Win32Exception(Marshal.GetLastWin32Error(), "Disposable fixture logon failed");
                created = true;
                evidence.ProcessId = info.pid;
                evidence.StartedSuspended = true;
                bool inJob;
                if (IsProcessInJob(info.process, IntPtr.Zero, out inJob)) evidence.ChildInJob = inJob;
            } finally { Marshal.ZeroFreeGlobalAllocUnicode(clear); }

            // Query the token of this exact suspended child, never a second
            // logon token. Its account, elevation and both session IDs must match.
            SecurityIdentifier logonSid = ChildLogonSid(info, fixtureSid, space.SessionId, evidence);
            if (sessionRootSpace != null && sessionRootSpace.Granted) {
                sessionRootSpace.AddLogonSid(logonSid);
            }
            if (dosDevicesSpace != null && dosDevicesSpace.Granted) {
                dosDevicesSpace.AddLogonSid(logonSid);
            }
            if (namedPipeSpace != null && namedPipeSpace.Granted) {
                namedPipeSpace.AddLogonSid(logonSid);
            }
            space.AddLogonSid(logonSid);
            evidence.NamespaceLogonAccessGranted = true;
            if (restrictedSpace != null && restrictedSpace.Granted) {
                restrictedSpace.AddLogonSid(logonSid);
            }
            appContainerSpace.AddLogonSid(logonSid);
            evidence.AppContainerNamespaceLogonAccessGranted = true;
            windowStationsSpace.AddLogonSid(logonSid);
            evidence.WindowStationsNamespaceLogonAccessGranted = true;
            // Microsoft recommends the actual client logon SID on interactive
            // GUI objects; Chromium copies these DACLs into sandbox GUI objects.
            gui.AddLogonSid(logonSid);
            evidence.GuiLogonAccessGranted = true;
            evidence.ResumePreviousCount = ResumeThread(info.thread);
            if (evidence.ResumePreviousCount != 1)
                throw new InvalidOperationException("Fixture child did not have exactly one initial suspension");
            evidence.Resumed = true;
            uint waited = WaitForSingleObject(info.process, timeout);
            if (waited == 0x102) {
                // This is only the test orchestrator we created. Never terminate
                // the product server, its browser or a running installer.
                StopOrchestrator(info, evidence);
                throw new TimeoutException("Standard-user fixture exceeded its deadline; application processes were not terminated");
            }
            if (waited != 0) {
                int error = Marshal.GetLastWin32Error();
                StopOrchestrator(info, evidence);
                throw new Win32Exception(error, "Fixture wait failed");
            }
            evidence.Exited = true;
            uint code;
            if (!GetExitCodeProcess(info.process, out code))
                throw new Win32Exception(Marshal.GetLastWin32Error(), "Fixture exit code unavailable");
            return code;
        } finally {
            try {
                if (created && !evidence.Resumed) {
                    evidence.SuspendedChildCleanupAttempted = true;
                    StopOrchestrator(info, evidence);
                }
            } finally {
                if (created) {
                    CloseHandle(info.thread);
                    CloseHandle(info.process);
                }
            }
        }
    }
}
'@

    $password = ConvertTo-SecureString ([guid]::NewGuid().ToString('N') + 'aA1!') -AsPlainText -Force
    $user = New-LocalUser -Name $name -Password $password -Description 'Aruba2930F EXE test account'
    $created = $true
    $sid = $user.SID.Value
    $users = Get-LocalGroup -SID 'S-1-5-32-545'
    Add-LocalGroupMember -Group $users.Name -Member $user -ErrorAction SilentlyContinue
    New-Item -ItemType Directory -Path $root,$resultDirectory -Force | Out-Null
    $fixtureInstaller = Join-Path $root 'Aruba2930F.exe'
    $fixturePrevious = Join-Path $root 'Aruba2930F-previous.exe'
    $fixtureNewer = Join-Path $root 'Aruba2930F-newer.exe'
    $fixtureTrial = Join-Path $root 'installed_distribution_validation.py'
    $fixtureProduct = Join-Path $root 'product.json'
    Copy-Item -LiteralPath $installerPath -Destination $fixtureInstaller
    Copy-Item -LiteralPath $previousPath -Destination $fixturePrevious
    Copy-Item -LiteralPath $newerPath -Destination $fixtureNewer
    Copy-Item -LiteralPath $trialPath -Destination $fixtureTrial
    Copy-Item -LiteralPath $productPath -Destination $fixtureProduct
    & icacls.exe $root /grant ("*" + $sid + ':(OI)(CI)RX') | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Fixture read ACL failed' }
    & icacls.exe $resultDirectory /grant ("*" + $sid + ':(OI)(CI)M') | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Fixture receipt ACL failed' }
    $desktopLease = [ArubaDistributionFixtureLogon]::GrantDesktop($sid)
    # Secondary logon shares the host session but does not necessarily inherit
    # access to its BaseNamedObjects directory. Extend that directory only for
    # this disposable SID, preserving the product objects' own security checks.
    $namespaceLease = [ArubaDistributionFixtureLogon]::OpenNamespaceLease($sid)
    $namespaceLease.Apply()
    $appContainerNamespaceLease = [ArubaDistributionFixtureLogon]::OpenAppContainerNamespaceLease($sid)
    $appContainerNamespaceLease.Apply()
    $windowStationsNamespaceLease = [ArubaDistributionFixtureLogon]::OpenWindowStationsNamespaceLease($sid)
    $windowStationsNamespaceLease.Apply()
    try {
        $sessionRootLease = [ArubaDistributionFixtureLogon]::OpenSessionRootLease($sid)
        $sessionRootLease.Apply()
    } catch {
        $sessionRootLeaseError = $_.Exception.GetType().Name + ':' + $_.Exception.Message
        if ($null -ne $sessionRootLease) {
            try { $sessionRootLease.Dispose() } catch { }
            $sessionRootLease = $null
        }
    }
    try {
        $restrictedNamespaceLease = [ArubaDistributionFixtureLogon]::OpenRestrictedNamespaceLease($sid)
        $restrictedNamespaceLease.Apply()
    } catch {
        $restrictedNamespaceLeaseError = $_.Exception.GetType().Name + ':' + $_.Exception.Message
        if ($null -ne $restrictedNamespaceLease) {
            try { $restrictedNamespaceLease.Dispose() } catch { }
            $restrictedNamespaceLease = $null
        }
    }
    try {
        $dosDevicesNamespaceLease = [ArubaDistributionFixtureLogon]::OpenDosDevicesNamespaceLease($sid)
        $dosDevicesNamespaceLease.Apply()
    } catch {
        $dosDevicesNamespaceLeaseError = $_.Exception.GetType().Name + ':' + $_.Exception.Message
        if ($null -ne $dosDevicesNamespaceLease) {
            try { $dosDevicesNamespaceLease.Dispose() } catch { }
            $dosDevicesNamespaceLease = $null
        }
    }
    try {
        $namedPipeAppContainerLease = [ArubaDistributionFixtureLogon]::OpenNamedPipeAppContainerLease($sid)
        $namedPipeAppContainerLease.Apply()
    } catch {
        $namedPipeAppContainerLeaseError = $_.Exception.GetType().Name + ':' + $_.Exception.Message
        if ($null -ne $namedPipeAppContainerLease) {
            try { $namedPipeAppContainerLease.Dispose() } catch { }
            $namedPipeAppContainerLease = $null
        }
    }
    try {
        Register-CimIndicationEvent -Query "SELECT * FROM Win32_ProcessStopTrace WHERE ProcessName = 'msedge.exe'" `
            -SourceIdentifier $edgeTraceSource -ErrorAction Stop | Out-Null
        $edgeTraceRegistered = $true
    } catch {
        $edgeTraceError = $_.Exception.GetType().Name
    }
    $arguments = @($fixtureTrial, '--installer', $fixtureInstaller, '--previous', $fixturePrevious,
                   '--newer', $fixtureNewer, '--output', $receipt, '--product', $fixtureProduct,
                   '--expected-user', $name, '--expected-desktop', $desktopLease.DesktopName,
                   '--expected-session', $namespaceLease.SessionId.ToString([Globalization.CultureInfo]::InvariantCulture),
                   '--fixture-account')
    foreach ($argument in $arguments) {
        # These arguments are files or fixed switches; Windows file names cannot
        # contain quotes, and no argument here ends with a directory separator.
        if ($argument.Contains('"') -or $argument.EndsWith('\')) { throw 'Unsafe fixture argument' }
    }
    $commandArguments = ($arguments | ForEach-Object { '"' + $_ + '"' }) -join ' '
    $hostLowBoxProbe = $null
    try {
        $hostLowBoxProbe = [ArubaDistributionFixtureLogon]::ProbeHostLowBox($name, $env:COMPUTERNAME, $password)
    } catch {
        $hostLowBoxProbe = 'err:' + $_.Exception.GetType().Name
    }
    if ($hostLowBoxProbe -notmatch 'fix_on_fix=True:0:') {
        try {
            $cdbExe = 'C:\Program Files (x86)\Windows Kits\10\Debuggers\x64\cdb.exe'
            $cscExe = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
            if ((Test-Path -LiteralPath $cdbExe -PathType Leaf) -and (Test-Path -LiteralPath $cscExe -PathType Leaf)) {
                $probeCs = Join-Path $root 'lowbox_probe.cs'
                $probeExe = Join-Path $root 'lowbox_probe.exe'
                $cdbScript = Join-Path $root 'cdb_cmds.txt'
                $cdbLog = Join-Path $resultDirectory 'cdb_trace.txt'
                @'
using System;
using System.Runtime.InteropServices;
static class Probe {
    [StructLayout(LayoutKind.Sequential)]
    struct SecCaps { public IntPtr sid, caps; public uint count, res; }
    [DllImport("advapi32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    static extern bool ConvertStringSidToSidW(string s, out IntPtr sid);
    [DllImport("kernelbase.dll", SetLastError = true)]
    static extern bool CreateAppContainerToken(IntPtr tok, ref SecCaps caps, out IntPtr outTok);
    [DllImport("kernel32.dll")]
    static extern bool CloseHandle(IntPtr h);
    static int Main() {
        IntPtr sid;
        if (!ConvertStringSidToSidW("S-1-15-2-1-2-3-4-5-6-7", out sid)) return 2;
        var caps = new SecCaps { sid = sid };
        IntPtr tok;
        bool ok = CreateAppContainerToken(IntPtr.Zero, ref caps, out tok);
        int err = ok ? 0 : Marshal.GetLastWin32Error();
        if (tok != IntPtr.Zero) CloseHandle(tok);
        Console.WriteLine("PROBE_RESULT=" + ok + ":" + err);
        return ok ? 0 : 1;
    }
}
'@ | Set-Content -LiteralPath $probeCs -Encoding ascii
                & $cscExe /nologo /platform:x64 ("/out:" + $probeExe) $probeCs | Out-Null
                if ($LASTEXITCODE -eq 0 -and (Test-Path -LiteralPath $probeExe -PathType Leaf)) {
                    $cdbStep1 = Join-Path $root 'cdb_step1.txt'
                    $cdbNcf = Join-Path $root 'cdb_ncf.txt'
                    @'
r rdx, r8
dq @r8 L3
dS poi(@r8+0x10)
gu
r eax
q
'@ | Set-Content -LiteralPath $cdbNcf -Encoding ascii
                    ('bp ntdll!NtCreateFile "$$><' + $cdbNcf + '"' + "`r`ng`r`n") | Set-Content -LiteralPath $cdbStep1 -Encoding ascii
                    ('bu kernelbase!CreateAppContainerToken "$$><' + $cdbStep1 + '"' + "`r`ng`r`n") | Set-Content -LiteralPath $cdbScript -Encoding ascii
                    $traceLaunch = [ArubaDistributionFixtureLogon+ChildLaunchEvidence]::new('lowbox_trace')
                    $childLaunches += $traceLaunch
                    $cdbArgs = ('-G -logo "' + $cdbLog + '" -cf "' + $cdbScript + '" "' + $probeExe + '"')
                    $cdbExit = [ArubaDistributionFixtureLogon]::Run($name, $env:COMPUTERNAME, $password,
                        $cdbExe, $cdbArgs, $root, $desktopLease, $namespaceLease, $appContainerNamespaceLease,
                        $windowStationsNamespaceLease, $sessionRootLease, $restrictedNamespaceLease, $dosDevicesNamespaceLease, $namedPipeAppContainerLease, $sid, $traceLaunch, 60000)
                    if (Test-Path -LiteralPath $cdbLog -PathType Leaf) {
                        $rawLines = @(Get-Content -LiteralPath $cdbLog -Encoding utf8 -ErrorAction SilentlyContinue)
                        $filtered = @($rawLines | Select-Object -Last 80 | ForEach-Object {
                            $line = $_ -replace [regex]::Escape($name), '<user>'
                            $line = $line -replace [regex]::Escape($env:COMPUTERNAME), '<host>'
                            $line = $line -replace 'S-1-5-21-[0-9-]+', '<user_sid>'
                            $line = $line -replace 'S-1-5-5-[0-9-]+', '<logon_sid>'
                            $line
                        })
                        $cdbLowBoxTrace = @{
                            exit_code = [uint32]$cdbExit
                            total_lines = $rawLines.Count
                            filtered_lines = $filtered
                        }
                    } else {
                        $cdbLowBoxTrace = @{ exit_code = [uint32]$cdbExit; error = 'no_log_file' }
                    }
                } else {
                    $cdbLowBoxTrace = @{ error = 'csc_failed_' + $LASTEXITCODE }
                }
            }
        } catch {
            $cdbLowBoxTrace = @{ error = $_.Exception.GetType().Name + ':' + $_.Exception.Message }
        }
    }
    $mainLaunch = [ArubaDistributionFixtureLogon+ChildLaunchEvidence]::new('lifecycle')
    $childLaunches += $mainLaunch
    $exitCode = [ArubaDistributionFixtureLogon]::Run($name, $env:COMPUTERNAME, $password,
        $python, $commandArguments, $root, $desktopLease, $namespaceLease, $appContainerNamespaceLease,
        $windowStationsNamespaceLease, $sessionRootLease, $restrictedNamespaceLease, $dosDevicesNamespaceLease, $namedPipeAppContainerLease, $sid, $mainLaunch, [uint32]($TimeoutSeconds * 1000))
    if (!(Test-Path -LiteralPath $receipt -PathType Leaf)) {
        throw "No standard-user lifecycle evidence was produced (exit $exitCode)"
    }
    $result = Get-Content -LiteralPath $receipt -Raw -Encoding utf8 | ConvertFrom-Json
    if ($exitCode -ne 0 -or !$result.ok -or !$result.passed) {
        # Preserve the actual product failure before checking missing later
        # phases; the full redacted cause and snapshot stay in the receipt.
        throw "Standard-user lifecycle failed in phase $($result.phase), fixture exit $exitCode, failure type $($result.failure.type)."
    }
    if (!$mainLaunch.StartedSuspended -or !$mainLaunch.TokenUserMatches -or !$mainLaunch.StandardToken -or
        !$mainLaunch.SessionMatches -or !$mainLaunch.NamespaceLogonAccessGranted -or
        !$mainLaunch.AppContainerNamespaceLogonAccessGranted -or
        !$mainLaunch.WindowStationsNamespaceLogonAccessGranted -or !$mainLaunch.GuiLogonAccessGranted -or
        !$mainLaunch.Resumed -or $mainLaunch.ResumePreviousCount -ne 1 -or !$mainLaunch.Exited) {
        throw 'Actual child logon-session authorization was not confirmed.'
    }
    $required = @('first_install', 'repeat_launch', 'running_app_blocks_update_and_uninstall',
                  'start_menu_relaunch', 'uninstall_preserves_user_state', 'older_fixture_install',
                  'upgrade_preserves_user_state', 'same_version_partial_repair', 'newer_fixture_install',
                  'corrupt_application_executable_repair', 'missing_uninstall_log_repair',
                  'registered_uninstall_and_reinstall', 'interrupted_installation_blocks_shortcut',
                  'older_download_preserves_newer', 'older_download_refuses_newer_partial',
                  'final_uninstall_preserves_user_state')
    foreach ($check in $required) {
        if (!$result.checks.$check.passed) { throw "Missing or failed lifecycle phase: $check" }
    }
    foreach ($label in @('installer','previous','newer')) {
        if ($result.artifacts.$label.sha256 -cne $expectedHashes[$label]) {
            throw "Lifecycle evidence is not for the exact $label EXE supplied"
        }
    }
    if (!$namespaceLease.Granted -or $result.namespace_probe.passed -ne $true -or
        $result.namespace_probe.expected_session_id -ne $namespaceLease.SessionId -or
        $result.namespace_probe.token_session_id -ne $namespaceLease.SessionId -or
        $result.namespace_probe.process_session_id -ne $namespaceLease.SessionId -or
        @($result.namespace_probe.local_mutex_cycle).Count -ne 5 -or
        ($result.namespace_probe.local_mutex_cycle -join ',') -cne 'absent,created,opened,closed,absent') {
        throw 'The same standard-user token did not pass the session namespace probe.'
    }
    $directoryAccess = @($result.namespace_probe.directory_access)
    $directoryMasks = @('0x00000007', '0x0000000F')
    if ($directoryAccess.Count -ne $directoryMasks.Count) {
        throw 'Missing native session namespace access evidence.'
    }
    for ($index = 0; $index -lt $directoryMasks.Count; $index++) {
        $probe = $directoryAccess[$index]
        if ($probe.path -cne $namespaceLease.DirectoryName -or
            $probe.access_mask -cne $directoryMasks[$index] -or
            $probe.ntstatus -ne 0 -or $probe.winerror -ne 0 -or
            $probe.opened -ne $true -or $probe.closed -ne $true) {
            throw "Native session namespace access probe failed for $($directoryMasks[$index])."
        }
    }
    foreach ($mutex in @('app','maintenance','download')) {
        if ($result.namespace_probe.product_mutexes_absent.$mutex -ne $true) {
            throw "The initial $mutex mutex was not confirmed absent under the fixture token."
        }
    }
    if ($exitCode -ne 0 -or !$result.ok -or !$result.passed -or
        $result.installer_sha256 -cne $expectedHashes.installer -or
        $result.identity.sid -cne $sid -or $result.identity.token_elevated -or
        $result.identity.token_session_id -ne $namespaceLease.SessionId -or
        $result.identity.process_session_id -ne $namespaceLease.SessionId -or
        $result.identity.expected_session_matches -ne $true -or
        !$result.identity.profile_matches_token -or !$result.identity.shell_folders_match_environment -or
        !$result.gui.expected_desktop_matches -or $result.gui.desktop -ine $desktopLease.DesktopName -or
        @($result.unresolved_fixture_processes).Count -ne 0) {
        throw "Standard-user lifecycle qualification failed in phase $($result.phase)"
    }
    Write-Host "Final EXE lifecycle passed under an actual standard-user token; Windows product type $($result.windows.product_type), build $($result.windows.build)."
} catch {
    $hostFailure = $_.Exception.Message
} finally {
    # If the orchestrator itself timed out or failed before taking its snapshot,
    # run a separate bounded, read-only capture under the SAME standard-user
    # token/profile/desktop. This mode cannot qualify a lifecycle pass, launch an
    # EXE, stop the server, or change program/data files.
    if ($hostFailure -and $created -and $desktopLease -and $namespaceLease -and $appContainerNamespaceLease -and $windowStationsNamespaceLease -and $commandArguments) {
        $haveDiagnostics = $false
        if (Test-Path -LiteralPath $receipt -PathType Leaf) {
            try {
                $partial = Get-Content -LiteralPath $receipt -Raw -Encoding utf8 | ConvertFrom-Json
                $haveDiagnostics = @($partial.diagnostics | Where-Object {
                    $_.owned_processes.processes -and $_.installation
                }).Count -gt 0
            } catch { }
        }
        if (!$haveDiagnostics) {
            try {
                $diagnosticReceipt = Join-Path $resultDirectory 'host-diagnostics.json'
                $diagnosticArguments = @($arguments)
                $outputIndex = [array]::IndexOf($diagnosticArguments, '--output') + 1
                if ($outputIndex -le 0) { throw 'Missing read-only diagnostic output argument' }
                $diagnosticArguments[$outputIndex] = $diagnosticReceipt
                $diagnosticArguments += '--diagnostics-only'
                $diagnosticCommand = ($diagnosticArguments | ForEach-Object { '"' + $_ + '"' }) -join ' '
                # A new CPWL call has its own logon session: query that child's
                # suspended token and keep its evidence separate from the trial.
                $diagnosticLaunch = [ArubaDistributionFixtureLogon+ChildLaunchEvidence]::new('failure_diagnostics')
                $childLaunches += $diagnosticLaunch
                $diagnosticExit = [ArubaDistributionFixtureLogon]::Run($name, $env:COMPUTERNAME, $password,
                    $python, $diagnosticCommand, $root, $desktopLease, $namespaceLease, $appContainerNamespaceLease,
                    $windowStationsNamespaceLease, $sessionRootLease, $restrictedNamespaceLease, $dosDevicesNamespaceLease, $namedPipeAppContainerLease, $sid, $diagnosticLaunch, 90000)
                if (Test-Path -LiteralPath $diagnosticReceipt -PathType Leaf) {
                    $hostDiagnostics = Get-Content -LiteralPath $diagnosticReceipt -Raw -Encoding utf8 |
                        ConvertFrom-Json -AsHashtable
                }
                if ($diagnosticExit -ne 0 -or !$hostDiagnostics.diagnostic_capture_complete) {
                    throw 'Read-only standard-user failure capture did not complete'
                }
            } catch { $hostDiagnosticFailure = $_.Exception.Message }
        }
    }
    if ($edgeTraceRegistered) {
        try {
            $captured = @(Get-Event -SourceIdentifier $edgeTraceSource -ErrorAction SilentlyContinue | Select-Object -First 64)
            foreach ($evt in $captured) {
                $trace = $evt.SourceEventArgs.NewEvent
                if ($null -ne $trace) {
                    $code = [uint32]$trace.ExitStatus
                    $edgeProcessStops += @{
                        pid = [uint32]$trace.ProcessID
                        parent_pid = [uint32]$trace.ParentProcessID
                        session_id = [uint32]$trace.SessionID
                        exit_status = $code
                        exit_status_hex = ('0x{0:X8}' -f $code)
                    }
                }
            }
        } catch {
            if (!$edgeTraceError) { $edgeTraceError = $_.Exception.GetType().Name }
        } finally {
            Unregister-Event -SourceIdentifier $edgeTraceSource -Force -ErrorAction SilentlyContinue
            Remove-Event -SourceIdentifier $edgeTraceSource -ErrorAction SilentlyContinue
        }
    }
    if ($created) {
        try {
            # Only this newly created account is inspected. No command lines,
            # unrelated-user windows, credentials or browser URLs are collected.
            $owned = @(Get-Process -IncludeUserName -ErrorAction Stop | Where-Object {
                $_.UserName -ieq ($env:COMPUTERNAME + '\' + $name)
            })
            foreach ($process in $owned) {
                $ownerAccount = [Security.Principal.NTAccount]::new($process.UserName)
                $ownerSid = $ownerAccount.Translate([Security.Principal.SecurityIdentifier]).Value
                if ($ownerSid -cne $sid) { throw 'Unexpected remaining-process owner SID' }
                $remainingFixtureProcesses += @{
                    pid=$process.Id; name=$process.ProcessName; session_id=$process.SessionId;
                    handle_count=$process.HandleCount; working_set_bytes=$process.WorkingSet64;
                    ownership='exact fixture account SID'
                }
            }
        } catch { $processInspectionFailed = $true }
    }
    if ($null -ne $namedPipeAppContainerLease) {
        try {
            $namedPipeAppContainerLease.Dispose()
            $namedPipeAppContainerAclRestored = $namedPipeAppContainerLease.Restored
            if (!$namedPipeAppContainerAclRestored) { throw 'Original NamedPipe AppContainer DACL restoration was not verified.' }
        } catch {
            $hostFailure = (($hostFailure, $_.Exception.Message) | Where-Object { $_ }) -join '; '
        }
    }
    if ($null -ne $dosDevicesNamespaceLease) {
        try {
            $dosDevicesNamespaceLease.Dispose()
            $dosDevicesNamespaceAclRestored = $dosDevicesNamespaceLease.Restored
            if (!$dosDevicesNamespaceAclRestored) { throw 'Original DosDevices namespace DACL restoration was not verified.' }
        } catch {
            $hostFailure = (($hostFailure, $_.Exception.Message) | Where-Object { $_ }) -join '; '
        }
    }
    if ($null -ne $restrictedNamespaceLease) {
        try {
            $restrictedNamespaceLease.Dispose()
            $restrictedNamespaceAclRestored = $restrictedNamespaceLease.Restored
            if (!$restrictedNamespaceAclRestored) { throw 'Original Restricted namespace DACL restoration was not verified.' }
        } catch {
            $hostFailure = (($hostFailure, $_.Exception.Message) | Where-Object { $_ }) -join '; '
        }
    }
    if ($null -ne $sessionRootLease) {
        try {
            $sessionRootLease.Dispose()
            $sessionRootAclRestored = $sessionRootLease.Restored
            if (!$sessionRootAclRestored) { throw 'Original session root namespace DACL restoration was not verified.' }
        } catch {
            $hostFailure = (($hostFailure, $_.Exception.Message) | Where-Object { $_ }) -join '; '
        }
    }
    if ($null -ne $windowStationsNamespaceLease) {
        try {
            $windowStationsNamespaceLease.Dispose()
            $windowStationsNamespaceAclRestored = $windowStationsNamespaceLease.Restored
            if (!$windowStationsNamespaceAclRestored) { throw 'Original WindowStations session namespace DACL restoration was not verified.' }
        } catch {
            $hostFailure = (($hostFailure, $_.Exception.Message) | Where-Object { $_ }) -join '; '
        }
    }
    if ($null -ne $appContainerNamespaceLease) {
        try {
            $appContainerNamespaceLease.Dispose()
            $appContainerNamespaceAclRestored = $appContainerNamespaceLease.Restored
            if (!$appContainerNamespaceAclRestored) { throw 'Original AppContainer session namespace DACL restoration was not verified.' }
        } catch {
            $hostFailure = (($hostFailure, $_.Exception.Message) | Where-Object { $_ }) -join '; '
        }
    }
    if ($null -ne $namespaceLease) {
        try {
            $namespaceLease.Dispose()
            $namespaceAclRestored = $namespaceLease.Restored
            if (!$namespaceAclRestored) { throw 'Original session namespace DACL restoration was not verified.' }
        } catch {
            $hostFailure = (($hostFailure, $_.Exception.Message) | Where-Object { $_ }) -join '; '
        }
    }
    if ($null -ne $desktopLease) {
        try {
            $desktopLease.Dispose()
            $desktopAclRestored = $desktopLease.StationRestored -and $desktopLease.DesktopRestored
            if (!$desktopAclRestored) { throw 'Original window station and desktop DACL restoration was not verified.' }
        } catch {
            $hostFailure = (($hostFailure, $_.Exception.Message) | Where-Object { $_ }) -join '; '
        }
    }
    if (Test-Path -LiteralPath $receipt -PathType Leaf) {
        Copy-Item -LiteralPath $receipt -Destination $outputPath -Force
    } else {
        @{ ok=$false; passed=$false; phase='fixture_host'; installer_sha256=$expectedHashes.installer;
           failure=@{ phase='fixture_host'; message=($hostFailure ?? 'The fixture did not produce evidence') } } |
            ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $outputPath -Encoding utf8
    }
    # Remove only the freshly created fixture account/profile. If a process is
    # still using the profile, leave it for disposable-runner teardown instead
    # of force-closing the product or recursively deleting an active profile.
    if ($created -and ($remainingFixtureProcesses.Count -gt 0 -or $processInspectionFailed)) {
        # Preserve the account and its files while any owned process remains;
        # runner teardown owns final cleanup, never force-kill product processes.
        $accountCleanupDeferred = $true
        $profileCleanupDeferred = $true
    } elseif ($created) {
        Remove-LocalUser -Name $name -ErrorAction SilentlyContinue
        $accountCleanupDeferred = [bool](Get-LocalUser -Name $name -ErrorAction SilentlyContinue)
        $fixtureProfile = Get-CimInstance Win32_UserProfile -Filter "SID = '$sid'" -ErrorAction SilentlyContinue
        if ($fixtureProfile) {
            if ($fixtureProfile.Loaded) {
                $profileCleanupDeferred = $true
            } else {
                $fixtureProfile | Remove-CimInstance -ErrorAction SilentlyContinue
                $profileCleanupDeferred = [bool](Get-CimInstance Win32_UserProfile -Filter "SID = '$sid'" -ErrorAction SilentlyContinue)
            }
        }
    }
    if ((Test-Path -LiteralPath $root) -and ($remainingFixtureProcesses.Count -gt 0 -or $processInspectionFailed)) {
        $filesCleanupDeferred = $true
    } elseif (Test-Path -LiteralPath $root) {
        Remove-Item -LiteralPath $root -Recurse -Force -ErrorAction SilentlyContinue
        $filesCleanupDeferred = Test-Path -LiteralPath $root
    }
    if ($hostFailure) {
        foreach ($logName in @('Microsoft-Windows-AppModel-Runtime/Admin', 'Application')) {
            try {
                $events = @(Get-WinEvent -FilterHashtable @{ LogName=$logName; StartTime=$fixtureStartUtc } -MaxEvents 12 -ErrorAction SilentlyContinue)
                foreach ($ev in $events) {
                    if ($logName -eq 'Application' -and $ev.ProviderName -notin @('Application Error', 'Windows Error Reporting', 'Microsoft-Windows-AppModel-Runtime')) {
                        continue
                    }
                    $hexMatches = @([regex]::Matches([string]$ev.Message, '0x[0-9A-Fa-f]{8}') | ForEach-Object { $_.Value } | Select-Object -Unique -First 8)
                    $failureEventLogSummary += @{
                        log = $logName
                        id = [int]$ev.Id
                        level = [int]$ev.Level
                        provider = [string]$ev.ProviderName
                        time_utc = $ev.TimeCreated.ToUniversalTime().ToString('o')
                        hex_codes = $hexMatches
                    }
                }
            } catch { }
        }
    }
    $final = Get-Content -LiteralPath $outputPath -Raw -Encoding utf8 | ConvertFrom-Json -AsHashtable
    $final.host_fixture = @{ github_hosted=$hosted; explicitly_opted_in=[bool]$AllowNonHostedFixture;
                            desktop_name=$(if ($desktopLease) { $desktopLease.DesktopName } else { $null });
                            scoped_gui_access_granted=($null -ne $desktopLease);
                            child_logon_launches=$childLaunches;
                            gui_logon_sids=@(if ($desktopLease) { $desktopLease.GrantedLogonSids });
                            station_access_mask='0x000F037F'; desktop_access_mask='0x000F01FF';
                            original_gui_dacls_restored=$desktopAclRestored;
                            namespace_session_id=$(if ($namespaceLease) { $namespaceLease.SessionId } else { $null });
                            namespace_directory=$(if ($namespaceLease) { $namespaceLease.DirectoryName } else { $null });
                            namespace_access_mask='0x0002000F';
                            scoped_namespace_access_granted=($null -ne $namespaceLease -and $namespaceLease.Granted);
                            namespace_logon_sids=@(if ($namespaceLease) { $namespaceLease.GrantedLogonSids });
                            namespace_original_logon_ace_masks=@(if ($namespaceLease) { $namespaceLease.OriginalLogonAceMasks });
                            namespace_original_dacl_summary=@(if ($namespaceLease) { $namespaceLease.OriginalDaclSummary });
                            original_namespace_dacl_restored=$namespaceAclRestored;
                            appcontainer_namespace_directory=$(if ($appContainerNamespaceLease) { $appContainerNamespaceLease.DirectoryName } else { $null });
                            appcontainer_namespace_access_granted=($null -ne $appContainerNamespaceLease -and $appContainerNamespaceLease.Granted);
                            appcontainer_namespace_logon_sids=@(if ($appContainerNamespaceLease) { $appContainerNamespaceLease.GrantedLogonSids });
                            appcontainer_original_logon_ace_masks=@(if ($appContainerNamespaceLease) { $appContainerNamespaceLease.OriginalLogonAceMasks });
                            appcontainer_original_dacl_summary=@(if ($appContainerNamespaceLease) { $appContainerNamespaceLease.OriginalDaclSummary });
                            original_appcontainer_namespace_dacl_restored=$appContainerNamespaceAclRestored;
                            windowstations_namespace_directory=$(if ($windowStationsNamespaceLease) { $windowStationsNamespaceLease.DirectoryName } else { $null });
                            windowstations_namespace_access_granted=($null -ne $windowStationsNamespaceLease -and $windowStationsNamespaceLease.Granted);
                            windowstations_namespace_logon_sids=@(if ($windowStationsNamespaceLease) { $windowStationsNamespaceLease.GrantedLogonSids });
                            windowstations_original_logon_ace_masks=@(if ($windowStationsNamespaceLease) { $windowStationsNamespaceLease.OriginalLogonAceMasks });
                            original_windowstations_namespace_dacl_restored=$windowStationsNamespaceAclRestored;
                            session_root_directory=$(if ($sessionRootLease) { $sessionRootLease.DirectoryName } else { $null });
                            session_root_access_granted=($null -ne $sessionRootLease -and $sessionRootLease.Granted);
                            session_root_original_logon_ace_masks=@(if ($sessionRootLease) { $sessionRootLease.OriginalLogonAceMasks });
                            session_root_lease_error=$sessionRootLeaseError;
                            original_session_root_dacl_restored=$sessionRootAclRestored;
                            restricted_namespace_directory=$(if ($restrictedNamespaceLease) { $restrictedNamespaceLease.DirectoryName } else { $null });
                            restricted_namespace_access_granted=($null -ne $restrictedNamespaceLease -and $restrictedNamespaceLease.Granted);
                            restricted_original_dacl_summary=@(if ($restrictedNamespaceLease) { $restrictedNamespaceLease.OriginalDaclSummary });
                            restricted_namespace_lease_error=$restrictedNamespaceLeaseError;
                            original_restricted_namespace_dacl_restored=$restrictedNamespaceAclRestored;
                            dosdevices_namespace_directory=$(if ($dosDevicesNamespaceLease) { $dosDevicesNamespaceLease.DirectoryName } else { $null });
                            dosdevices_namespace_access_granted=($null -ne $dosDevicesNamespaceLease -and $dosDevicesNamespaceLease.Granted);
                            dosdevices_original_dacl_summary=@(if ($dosDevicesNamespaceLease) { $dosDevicesNamespaceLease.OriginalDaclSummary });
                            dosdevices_namespace_lease_error=$dosDevicesNamespaceLeaseError;
                            original_dosdevices_namespace_dacl_restored=$dosDevicesNamespaceAclRestored;
                            namedpipe_appcontainer_directory=$(if ($namedPipeAppContainerLease) { $namedPipeAppContainerLease.DirectoryName } else { $null });
                            namedpipe_appcontainer_access_granted=($null -ne $namedPipeAppContainerLease -and $namedPipeAppContainerLease.Granted);
                            namedpipe_appcontainer_original_dacl_summary=@(if ($namedPipeAppContainerLease) { $namedPipeAppContainerLease.OriginalDaclSummary });
                            namedpipe_appcontainer_lease_error=$namedPipeAppContainerLeaseError;
                            original_namedpipe_appcontainer_dacl_restored=$namedPipeAppContainerAclRestored;
                            host_lowbox_probe=$hostLowBoxProbe;
                            cdb_lowbox_trace=$cdbLowBoxTrace;
                            edge_process_stop_trace_registered=$edgeTraceRegistered;
                            edge_process_stop_trace_error=$edgeTraceError;
                            edge_process_stops=$edgeProcessStops;
                            failure_event_log_summary=$failureEventLogSummary;
                            profile_cleanup_deferred_until_runner_teardown=$profileCleanupDeferred;
                            account_cleanup_deferred=$accountCleanupDeferred;
                            temporary_files_cleanup_deferred=$filesCleanupDeferred;
                            orchestrator_exit_code=$exitCode;
                            remaining_fixture_processes=$remainingFixtureProcesses;
                            remaining_process_inspection_failed=$processInspectionFailed }
    if ($hostDiagnostics) { $final.host_diagnostics = $hostDiagnostics }
    if ($hostDiagnosticFailure) { $final.host_diagnostic_failure = $hostDiagnosticFailure }
    if ($hostFailure) {
        $final.ok = $false
        $final.passed = $false
        $final.host_failure = $hostFailure
    }
    $final | ConvertTo-Json -Depth 24 | Set-Content -LiteralPath $outputPath -Encoding utf8
}
if ($hostFailure) { throw $hostFailure }
