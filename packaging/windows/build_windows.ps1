# Build script for Windows portable executable and Inno Setup installer
$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ProjectRoot = (Resolve-Path (Join-Path $ScriptDir "..\..")).Path
$SpecFile = Join-Path $ScriptDir "evofox_blaze.spec"
$IssFile = Join-Path $ScriptDir "installer.iss"
$DistDir = Join-Path $ProjectRoot "dist"
$BuildDir = Join-Path $ProjectRoot "build"

New-Item -ItemType Directory -Force -Path $DistDir | Out-Null

Write-Host "==> Checking PyInstaller..."
python -m PyInstaller --version | Out-Null

Write-Host "==> Building Windows directory bundle (for fast installer)..."
$env:EVOFOX_ONEFILE = "0"
python -m PyInstaller --noconfirm --clean `
    --distpath (Join-Path $BuildDir "win_onedir") `
    --workpath (Join-Path $BuildDir "win_work_onedir") `
    $SpecFile

Write-Host "==> Building Windows portable single file executable..."
$env:EVOFOX_ONEFILE = "1"
python -m PyInstaller --noconfirm --clean `
    --distpath $DistDir `
    --workpath (Join-Path $BuildDir "win_work_onefile") `
    $SpecFile
Remove-Item Env:EVOFOX_ONEFILE -ErrorAction SilentlyContinue

$IsccCandidates = @(
    (Get-Command iscc -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -ErrorAction SilentlyContinue),
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "${env:ProgramFiles}\Inno Setup 6\ISCC.exe",
    "${env:LOCALAPPDATA}\Programs\Inno Setup 6\ISCC.exe"
) | Where-Object { $_ -and (Test-Path $_) }

if ($IsccCandidates) {
    $Iscc = $IsccCandidates[0]
    Write-Host "==> Building Inno Setup installer with $Iscc..."
    & $Iscc $IssFile
    Write-Host "==> Installer created in $DistDir\EvoFox-Blaze-Control-Setup.exe"
} else {
    Write-Warning "Inno Setup (ISCC.exe) not found. Portable EXE is ready at $DistDir\EvoFox-Blaze-Control.exe"
    Write-Warning "Install Inno Setup 6 and re-run to also create EvoFox-Blaze-Control-Setup.exe."
}
