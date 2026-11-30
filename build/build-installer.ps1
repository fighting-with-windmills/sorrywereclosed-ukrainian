#Requires -Version 5.1
<#
.SYNOPSIS
    Builds dist\SWC-Ukrainian-Installer.zip - the console installer that needs
    neither Python nor the .NET SDK on the player's machine.

.DESCRIPTION
    The archive contains:
      * CPython (python-embed) + the wheels the tools import (UnityPy, fontTools)
      * a self-contained AssemblyPatcher.exe
      * tools\*.py, translations\uk and the licenses
    It contains NO game files.  The installer patches the player's own copy,
    so building and sharing this archive does not need the publisher's
    permission - unlike pre-patched .bundle files.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File build\build-installer.ps1

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File build\build-installer.ps1 -Clean
#>
[CmdletBinding()]
param(
    [string]$Python = "python",
    [switch]$Clean
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$DistRoot = Join-Path $RepoRoot "dist"
$CacheDir = Join-Path $PSScriptRoot ".cache"
$AppName = "SWC-Ukrainian-Installer"
$AppDir = Join-Path $DistRoot $AppName
$ZipPath = Join-Path $DistRoot "$AppName.zip"

# python-embed builds that already exist; the URL never changes.
$EmbedVersions = @{
    "3.10" = "3.10.11"
    "3.11" = "3.11.9"
    "3.12" = "3.12.8"
    "3.13" = "3.13.1"
}

function Step([string]$Text) {
    Write-Host ""
    Write-Host "==> $Text" -ForegroundColor Cyan
}

if ($Clean) {
    Step "Cleaning previous build"
    Remove-Item $AppDir -Recurse -Force -ErrorAction SilentlyContinue
    Remove-Item $ZipPath -Force -ErrorAction SilentlyContinue
}

# --------------------------------------------------------------------------
# Toolchain checks
# --------------------------------------------------------------------------

Step "Checking the build toolchain"

$PythonVersion = & $Python -c "import sys; print('%d.%d' % sys.version_info[:2])"
if ($LASTEXITCODE -ne 0) {
    throw "Python not found. Install Python 3.10-3.13 and re-run the script."
}
if (-not $EmbedVersions.ContainsKey($PythonVersion)) {
    throw "Python $PythonVersion is not supported. Use 3.10, 3.11, 3.12 or 3.13."
}
$EmbedVersion = $EmbedVersions[$PythonVersion]
Write-Host "    Python: $PythonVersion (embed build $EmbedVersion)"

if (-not (Get-Command dotnet -ErrorAction SilentlyContinue)) {
    throw "The .NET 8 SDK is required to BUILD the installer (players don't need it)."
}

New-Item -ItemType Directory -Force -Path $CacheDir, $DistRoot | Out-Null

# --------------------------------------------------------------------------
# 1. CPython embed
# --------------------------------------------------------------------------

Step "Preparing python-embed $EmbedVersion"

$EmbedZip = Join-Path $CacheDir "python-$EmbedVersion-embed-amd64.zip"
if (-not (Test-Path $EmbedZip)) {
    $Url = "https://www.python.org/ftp/python/$EmbedVersion/python-$EmbedVersion-embed-amd64.zip"
    Write-Host "    downloading $Url"
    Invoke-WebRequest -Uri $Url -OutFile $EmbedZip
}

$RuntimeDir = Join-Path $AppDir "runtime"
New-Item -ItemType Directory -Force -Path $RuntimeDir | Out-Null
Expand-Archive -Path $EmbedZip -DestinationPath $RuntimeDir -Force

# --------------------------------------------------------------------------
# 2. Third-party wheels
# --------------------------------------------------------------------------

Step "Downloading wheels (UnityPy, fontTools and their dependencies)"

$WheelDir = Join-Path $CacheDir "wheels-$PythonVersion"
New-Item -ItemType Directory -Force -Path $WheelDir | Out-Null

& $Python -m pip download --dest $WheelDir --only-binary=:all: UnityPy fonttools
if ($LASTEXITCODE -ne 0) {
    throw "pip download failed. If a dependency has no wheel for Python $PythonVersion, retry with 3.10-3.12."
}

$SitePackages = Join-Path $RuntimeDir "Lib\site-packages"
New-Item -ItemType Directory -Force -Path $SitePackages | Out-Null

$Wheels = Get-ChildItem $WheelDir -Filter *.whl
if (-not $Wheels) {
    throw "No wheels were downloaded."
}
$TempZip = Join-Path $CacheDir "wheel.zip"
foreach ($Wheel in $Wheels) {
    Copy-Item $Wheel.FullName $TempZip -Force
    Expand-Archive -Path $TempZip -DestinationPath $SitePackages -Force
}
Write-Host "    unpacked $($Wheels.Count) wheels into runtime\Lib\site-packages"

# Keep the exact runtime contents reproducible / diagnosable.
$BuildInfo = @(
    "python-embed $EmbedVersion",
    "built $(Get-Date -Format 'yyyy-MM-dd HH:mm')",
    ""
) + ($Wheels | ForEach-Object { $_.Name } | Sort-Object)
$BuildInfo | Set-Content -Path (Join-Path $RuntimeDir "BUILD-INFO.txt") -Encoding Ascii

# Enable site-packages inside the embedded interpreter.
$Pth = Get-ChildItem $RuntimeDir -Filter "python*._pth" | Select-Object -First 1
if (-not $Pth) {
    throw "python*._pth not found in the embed archive."
}
# A ._pth file puts the interpreter in isolated mode: neither the script
# directory nor PYTHONPATH is searched.  Add the packaged folders explicitly.
$PthLines = @(Get-Content $Pth.FullName)
foreach ($Entry in @("..\tools", "..\installer", "Lib\site-packages", "import site")) {
    if ($PthLines -notcontains $Entry) {
        $PthLines += $Entry
    }
}
Set-Content -Path $Pth.FullName -Value $PthLines -Encoding Ascii

& (Join-Path $RuntimeDir "python.exe") -c "import UnityPy, fontTools; print('runtime OK')"
if ($LASTEXITCODE -ne 0) {
    throw "The bundled interpreter cannot import UnityPy/fontTools."
}

# --------------------------------------------------------------------------
# 3. Self-contained AssemblyPatcher.exe
# --------------------------------------------------------------------------

Step "Publishing AssemblyPatcher (self-contained win-x64)"

$PatcherOut = Join-Path $CacheDir "patcher-$PythonVersion"
Remove-Item $PatcherOut -Recurse -Force -ErrorAction SilentlyContinue

$Project = Join-Path $RepoRoot "tools\AssemblyPatcher\AssemblyPatcher.csproj"
& dotnet publish $Project `
    -c Release `
    -r win-x64 `
    --self-contained true `
    -p:PublishSingleFile=true `
    -p:EnableCompressionInSingleFile=true `
    -p:DebugType=None `
    -p:DebugSymbols=false `
    -o $PatcherOut
if ($LASTEXITCODE -ne 0) {
    throw "dotnet publish failed."
}

$PatcherExe = Join-Path $PatcherOut "AssemblyPatcher.exe"
if (-not (Test-Path $PatcherExe)) {
    throw "AssemblyPatcher.exe was not produced."
}
Copy-Item $PatcherExe (Join-Path $AppDir "AssemblyPatcher.exe") -Force

# --------------------------------------------------------------------------
# 4. Locales, scripts, licenses
# --------------------------------------------------------------------------

Step "Copying the localization and the tools"

New-Item -ItemType Directory -Force -Path (Join-Path $AppDir "installer") | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $AppDir "tools") | Out-Null

Copy-Item (Join-Path $RepoRoot "installer\*.cmd") $AppDir -Force
Copy-Item (Join-Path $RepoRoot "installer\*.py") (Join-Path $AppDir "installer") -Force
Copy-Item (Join-Path $RepoRoot "tools\*.py") (Join-Path $AppDir "tools") -Force

# The interpreter is isolated, so verify the packaged module layout explicitly.
& (Join-Path $RuntimeDir "python.exe") -c "import apply, verify, restore, fonts; print('tools OK')"
if ($LASTEXITCODE -ne 0) {
    throw "The bundled interpreter cannot import the localization tools."
}

Copy-Item (Join-Path $RepoRoot "translations") (Join-Path $AppDir "translations") -Recurse -Force
Remove-Item (Join-Path $AppDir "translations\uk\meta.json") -Force -ErrorAction SilentlyContinue
Get-ChildItem (Join-Path $AppDir "translations") -Recurse -Filter "__pycache__" -Directory -ErrorAction SilentlyContinue |
    Remove-Item -Recurse -Force -ErrorAction SilentlyContinue

foreach ($File in @("LICENSE", "NOTICE.md", "README.md")) {
    Copy-Item (Join-Path $RepoRoot $File) $AppDir -Force
}

# cmd.exe wants CRLF even if the repository stores LF.
foreach ($CmdFile in Get-ChildItem $AppDir -Filter "*.cmd") {
    $Text = [IO.File]::ReadAllText($CmdFile.FullName)
    $Text = $Text -replace "`r?`n", "`r`n"
    [IO.File]::WriteAllText($CmdFile.FullName, $Text, [Text.Encoding]::ASCII)
}

# --------------------------------------------------------------------------
# 5. Archive + checksum
# --------------------------------------------------------------------------

Step "Packing $AppName.zip"

if (Test-Path $ZipPath) {
    Remove-Item $ZipPath -Force
}
Compress-Archive -Path (Join-Path $AppDir "*") -DestinationPath $ZipPath -CompressionLevel Optimal

$Hash = (Get-FileHash $ZipPath -Algorithm SHA256).Hash
$SumsPath = Join-Path $DistRoot "SHA256SUMS.txt"
"$Hash  $AppName.zip" | Set-Content -Path $SumsPath -Encoding Ascii

$SizeMb = [math]::Round((Get-Item $ZipPath).Length / 1MB, 1)

Write-Host ""
Write-Host "Built : $ZipPath" -ForegroundColor Green
Write-Host "Size  : $SizeMb MB"
Write-Host "SHA256: $Hash"
Write-Host ""
Write-Host "Smoke test: unpack the ZIP and run install.cmd --check"
