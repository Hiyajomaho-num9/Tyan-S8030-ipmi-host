# Build standalone Windows GUI executable: dist\TyanS8030IpmiHost.exe
$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$BuildDir = Join-Path $RepoRoot "build"
$DistDir = Join-Path $RepoRoot "dist"
$SrcDir = Join-Path $RepoRoot "src"
$IconPath = Join-Path $BuildDir "tyan_s8030_ipmi_host.ico"

Get-Process -Name "TyanS8030IpmiHost", "TyanS8030FanControl" -ErrorAction SilentlyContinue | Stop-Process -Force
New-Item -ItemType Directory -Force -Path $BuildDir | Out-Null

python -c "import sys; sys.path.insert(0, r'$SrcDir'); from tyan_s8030_host.desktop.tray import generate_fan_icon; generate_fan_icon(r'$IconPath', (57, 201, 126, 255), (76, 141, 255, 255))"

python -m PyInstaller `
    --noconfirm --clean --onefile --windowed `
    --paths $SrcDir `
    --name TyanS8030IpmiHost `
    --distpath $DistDir `
    --workpath (Join-Path $BuildDir "pyinstaller") `
    --specpath $BuildDir `
    --icon $IconPath `
    --collect-submodules tyan_s8030_host `
    --hidden-import websockets `
    --hidden-import websockets.legacy `
    --hidden-import websockets.legacy.client `
    --hidden-import requests `
    --hidden-import urllib3 `
    --hidden-import win32api `
    --hidden-import win32con `
    --hidden-import win32gui `
    --hidden-import pywintypes `
    --exclude-module numpy `
    --exclude-module scipy `
    --exclude-module matplotlib `
    --exclude-module pandas `
    --exclude-module cv2 `
    --exclude-module torch `
    --exclude-module unittest `
    --exclude-module pydoc `
    (Join-Path $RepoRoot "main.py")

Write-Host "Build completed: $(Join-Path $DistDir 'TyanS8030IpmiHost.exe')"
