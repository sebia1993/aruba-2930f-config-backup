[CmdletBinding()]
param(
    [string]$PythonPath = "python",
    [switch]$SkipAudit,
    [switch]$SkipCoverage
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
$repoRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot "..")).Path
Push-Location $repoRoot

function Invoke-Checked {
    param(
        [Parameter(Mandatory = $true)][string]$Command,
        [Parameter(Mandatory = $true)][string[]]$Arguments
    )
    & $Command @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "Command failed with exit code ${LASTEXITCODE}: $Command $($Arguments -join ' ')"
    }
}

try {
    $env:PYTHONUTF8 = "1"
    $env:PYTHONIOENCODING = "utf-8"
    $env:PYTHONPATH = @((Join-Path $repoRoot "src"), (Join-Path $repoRoot "shared/src")) -join [IO.Path]::PathSeparator
    $env:QT_QPA_PLATFORM = "offscreen"

    Invoke-Checked $PythonPath @("-c", "import platform,sys; assert sys.version_info[:2] == (3,14); assert platform.architecture()[0] == '64bit'")
    Invoke-Checked $PythonPath @("-m", "pip", "check")
    Invoke-Checked $PythonPath @("tools/check_version.py")
    Invoke-Checked $PythonPath @("tools/check_no_secrets.py")
    Invoke-Checked $PythonPath @("-m", "ruff", "check", ".")
    Invoke-Checked $PythonPath @("-m", "ruff", "format", "--check", ".")
    Invoke-Checked $PythonPath @("-m", "mypy", "src", "shared/src")

    $pytestArguments = @("-m", "pytest")
    if (-not $SkipCoverage) {
        $coveragePath = Join-Path $repoRoot "artifacts\coverage.xml"
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $coveragePath) | Out-Null
        $pytestArguments += @(
            "--cov=aruba2930f_backup",
            "--cov=aruba2930f_shared",
            "--cov-branch",
            "--cov-report=term-missing",
            "--cov-report=xml:$coveragePath"
        )
    }
    Invoke-Checked $PythonPath $pytestArguments
    if (-not $SkipCoverage) {
        [xml]$coverage = Get-Content -LiteralPath $coveragePath -Raw
        $cellCoverage = @($coverage.SelectNodes("//class") | Where-Object {
            ($_.filename -replace '\\', '/') -match '(^|/)aruba2930f_shared/excel\.py$'
        })
        if ($cellCoverage.Count -ne 1 -or [double]$cellCoverage[0].'line-rate' -eq 0) {
            throw "Shared Excel implementation is missing from test coverage."
        }
    }

    if (-not $SkipAudit) {
        # Paramiko 5.0.0 upgrade is pending validation; both SSH paths block ssh-rsa.
        Invoke-Checked $PythonPath @(
            "-m", "pip_audit", "-r", "requirements-lock.txt", "--strict",
            "--ignore-vuln", "CVE-2026-44405"
        )
    }
    Write-Host "Repository validation passed."
}
finally {
    Pop-Location
}
