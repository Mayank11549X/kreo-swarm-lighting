# Builds the portable app: dist\KreoSwarmLighting-<version>-win64.zip
# Usage (from anywhere):  powershell -ExecutionPolicy Bypass -File scripts\build.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$python = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    py -3 -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw "Could not create .venv. Install Python 3.10+ from python.org first." }
}
& $python -m pip install --quiet --disable-pip-version-check -e . "pyinstaller>=6.0"
if ($LASTEXITCODE -ne 0) { throw "Installing the build tools failed." }

$version = & $python -c "import kreo_backlight; print(kreo_backlight.__version__)"
$work = Join-Path $root "build"
New-Item -ItemType Directory -Force $work | Out-Null
& $python packaging\make_icon.py "$work\app.ico"
& $python packaging\version_info.py "$work\version_info.txt"
if ($LASTEXITCODE -ne 0) { throw "Preparing the icon or version info failed." }

$name = "Kreo Swarm Lighting"
$app = Join-Path $root "dist\$name"

# PyInstaller replaces the whole app folder. If you've been using the copy in
# dist, keep its settings safe, and put them back after the zip is made (the
# zip always ships with an empty data folder).
$kept = Join-Path $work "data-kept"
if (Test-Path "$app\data") {
    if (Test-Path $kept) { Remove-Item -Recurse -Force $kept }
    try { Move-Item "$app\data" $kept }
    catch { throw "Close Kreo Swarm Lighting (it's using dist\$name\data) and run the build again." }
}
try {
    & $python -m PyInstaller --noconfirm --clean --windowed `
        --name $name `
        --icon "$work\app.ico" `
        --version-file "$work\version_info.txt" `
        --paths "$root\src" `
        --collect-submodules kreo_backlight `
        --exclude-module tkinter `
        --specpath $work --workpath "$work\pyinstaller" --distpath "$root\dist" `
        packaging\launcher.py
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed." }

    # Portable: settings and logs go in "data" next to the exe.
    New-Item -ItemType Directory -Force "$app\data" | Out-Null
    Copy-Item README.md, LICENSE -Destination $app

    $zip = Join-Path $root "dist\KreoSwarmLighting-$version-win64.zip"
    if (Test-Path $zip) { Remove-Item $zip }
    Compress-Archive -Path $app -DestinationPath $zip
    Write-Host "Built $zip"
}
finally {
    if (Test-Path $kept) {
        if (Test-Path "$app\data") { Remove-Item -Recurse -Force "$app\data" }
        New-Item -ItemType Directory -Force $app | Out-Null
        Move-Item $kept "$app\data"
        Write-Host "Kept your settings in dist\$name\data"
    }
}
