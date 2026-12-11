# Builds CacheFlow.exe (PyInstaller) and the per-user setup .exe (Inno Setup) on Windows.
#
#   powershell -ExecutionPolicy Bypass -File packaging\build.ps1
#
# Needs Python 3.11+ and Inno Setup 6.3 or newer (https://jrsoftware.org/isdl.php).
# The UI in web\static is already built and committed; run `npm run build` in ui\ first
# only if you changed it. Output: dist\CacheFlow-Setup-<version>.exe
param([string]$Version = "")
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

if (-not $Version) {
    $Version = (Select-String -Path pyproject.toml -Pattern '^version\s*=\s*"([^"]+)"').Matches[0].Groups[1].Value
}
Write-Host "Building CacheFlow $Version"

# A clean, separate environment so nothing else on this PC ends up in the .exe.
if (-not (Test-Path .build-venv)) { python -m venv .build-venv }
$py = Join-Path $root ".build-venv\Scripts\python.exe"
& $py -m pip install --quiet --upgrade pip
& $py -m pip install --quiet "pyinstaller>=6.10" "pywebview>=5,<7"
if ($LASTEXITCODE) { throw "pip install failed" }

Remove-Item -Recurse -Force build\CacheFlow, dist\CacheFlow -ErrorAction SilentlyContinue
& $py -m PyInstaller packaging\cacheflow.spec --noconfirm --distpath dist --workpath build
if ($LASTEXITCODE) { throw "PyInstaller failed" }

# Quick check before packing: the .exe starts its server, serves the page and loads the window parts.
$check = Join-Path $env:TEMP "cacheflow-self-test.json"
$p = Start-Process -FilePath dist\CacheFlow\CacheFlow.exe -ArgumentList "--self-test", "`"$check`"" -Wait -PassThru
Get-Content $check
if ($p.ExitCode) { throw "Self-test failed (see above)" }

$iscc = @(
    (Get-Command ISCC.exe -ErrorAction SilentlyContinue).Source,
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
) | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
if (-not $iscc) { throw "Inno Setup wasn't found. Install it from https://jrsoftware.org/isdl.php" }
& $iscc "/DAppVersion=$Version" packaging\cacheflow.iss
if ($LASTEXITCODE) { throw "Inno Setup failed" }
Write-Host "Done: dist\CacheFlow-Setup-$Version.exe"
