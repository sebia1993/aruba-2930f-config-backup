[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$PortableZip,
    [Parameter(Mandatory)][string]$OutputDirectory,
    [string]$PythonPath = 'python',
    [string]$ProductConfig,
    [string]$Compiler,
    [ValidatePattern('^\d+\.\d+\.\d+$')][string]$FixtureVersion,
    [switch]$AllowDirty
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
if (!$ProductConfig) { $ProductConfig = Join-Path $repo 'packaging/windows-product.json' }
$ProductConfig = (Resolve-Path -LiteralPath $ProductConfig).Path
$product = Get-Content -LiteralPath $ProductConfig -Raw -Encoding utf8 | ConvertFrom-Json
$archive = (Resolve-Path -LiteralPath $PortableZip).Path
$sidecar = [IO.Path]::ChangeExtension($archive, '.sha256')
$checksum = (Get-Content -LiteralPath $sidecar -Raw).Trim() -split '\s+', 2
if ($checksum.Count -ne 2 -or $checksum[1] -cne [IO.Path]::GetFileName($archive) -or
    $checksum[0] -ine (Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash) {
    throw 'Portable source ZIP checksum does not match.'
}
if (!$Compiler) {
    $installed = Get-Command ISCC.exe -ErrorAction SilentlyContinue
    if ($installed) { $Compiler = $installed.Source }
    else { $Compiler = Join-Path ([Environment]::GetFolderPath('ProgramFilesX86')) 'Inno Setup 6\ISCC.exe' }
}
$Compiler = (Resolve-Path -LiteralPath $Compiler).Path
$csc = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
if (!(Test-Path -LiteralPath $csc)) { throw 'Windows .NET Framework compiler is required on the build host.' }
$out = [IO.Directory]::CreateDirectory($ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputDirectory)).FullName
if (@(Get-ChildItem -LiteralPath $out -Force).Count -ne 0) { throw 'Installer output directory must be empty.' }
$temp = [IO.Directory]::CreateDirectory((Join-Path ([IO.Path]::GetTempPath()) ('aruba-distribution-build-' + [guid]::NewGuid().ToString('N')))).FullName

function Invoke-Checked {
    param([string]$Command, [string[]]$Arguments)
    & $Command @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Build command failed with exit code ${LASTEXITCODE}: $Command" }
}

Push-Location $repo
try {
    $dirty = @(& git status --porcelain --untracked-files=no)
    if ($LASTEXITCODE -ne 0) { throw 'Could not inspect git working tree status.' }
    if ($dirty.Count -gt 0 -and !$AllowDirty) {
        throw 'Tracked working tree has uncommitted changes; commit or stash before building an installer (or pass -AllowDirty for local drafts).'
    }
    $payload = Join-Path $temp 'payload'
    $definitions = Join-Path $temp 'definitions'
    $prepare = @('tools/windows_product.py', 'prepare', '--zip', $archive,
        '--config', $ProductConfig, '--payload', $payload, '--definitions', $definitions)
    if ($FixtureVersion) { $prepare += @('--fixture-version', $FixtureVersion) }
    Invoke-Checked $PythonPath $prepare
    $version = (Get-Content -LiteralPath (Join-Path $payload 'VERSION.txt') -Raw).Trim()
    $constants = Join-Path $definitions 'ProductConfig.cs'
    $metadata = Join-Path $definitions 'BuildInfo.cs'
    $manifest = Join-Path $PSScriptRoot 'download-launcher.manifest'
    $application = Join-Path $PSScriptRoot 'app-launcher.cs'
    $launcher = Join-Path $PSScriptRoot 'download-launcher.cs'
    $common = @('/nologo', '/platform:x64', '/optimize+', '/codepage:65001', '/r:System.Windows.Forms.dll',
        '/r:System.Web.Extensions.dll', '/r:System.Core.dll')

    $tests = Join-Path $temp 'LauncherPolicyTests.exe'
    Invoke-Checked $csc ($common + @('/target:exe', '/main:DownloadLauncherTests', "/out:$tests",
        $launcher, $application, $constants, $metadata, (Join-Path $PSScriptRoot 'download-launcher-tests.cs')))
    Invoke-Checked $tests @()

    $appExe = Join-Path $payload $product.applicationExe
    Invoke-Checked $csc ($common + @('/target:winexe', '/main:AppLauncher', "/out:$appExe",
        "/win32manifest:$manifest", $application, $constants, $metadata))
    Invoke-Checked (Join-Path $payload 'runtime/python.exe') @('-B', '-X', 'utf8',
        (Join-Path $payload 'server.py'), '--smoke-test')
    Invoke-Checked $PythonPath @('tools/windows_product.py', 'manifest', '--payload', $payload,
        '--config', $ProductConfig, '--version', $version, '--definitions', $definitions)

    Invoke-Checked $Compiler @("/DProductVersion=$version", "/DPayload=$payload",
        "/DProductDefinitions=$(Join-Path $definitions 'ProductConfig.iss')", "/O$temp",
        "/DPayloadInventory=$(Join-Path $definitions 'PayloadInventory.iss')",
        "/DPayloadDirectories=$(Join-Path $definitions 'PayloadDirectories.iss')",
        (Join-Path $PSScriptRoot 'windows-installer.iss'))
    $inner = Join-Path $temp 'Product-Setup.exe'
    if (!(Test-Path -LiteralPath $inner -PathType Leaf)) { throw 'Inner setup was not built.' }
    $entry = Join-Path $out $product.publicExe
    Invoke-Checked $csc ($common + @('/target:winexe', '/main:DownloadLauncher', "/out:$entry",
        "/win32manifest:$manifest", "/resource:$inner,Product.Setup", $launcher, $application, $constants, $metadata))
    $digest = (Get-FileHash -LiteralPath $entry -Algorithm SHA256).Hash.ToLowerInvariant()
    [IO.File]::WriteAllText("$entry.sha256", "$digest  $($product.publicExe)`n", [Text.UTF8Encoding]::new($false))
    $commit = (& git rev-parse HEAD).Trim()
    if ($LASTEXITCODE -ne 0) { throw 'Could not determine build commit.' }
    $info = [ordered]@{
        productId = $product.productId
        version = $version
        artifact = $product.publicExe
        sha256 = $digest
        sourceCommit = $commit
        sourceTreeDirty = ($dirty.Count -gt 0)
        portableSha256 = $checksum[0].ToLowerInvariant()
        fixtureBuild = [bool]$FixtureVersion
        fixtureDescription = $(if ($FixtureVersion) { 'Current source repackaged to exercise version transitions; not a historical release.' } else { $null })
        architecture = 'windows-x64'
        authenticodeSigned = $false
        actualWindows11ClientValidated = $false
    }
    $info | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $out 'distribution-info.json') -Encoding utf8
    Write-Host "Built $($product.publicExe) version $version ($digest)"
}
finally {
    Pop-Location
    Remove-Item -LiteralPath $temp -Recurse -Force
}
