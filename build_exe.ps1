# Builds dist\NuzlockeTracker\NuzlockeTracker.exe (windowed, with the app icon) and points the
# Desktop shortcut at it. A real .exe gets its own taskbar icon; Microsoft Store Python would
# otherwise show the Python logo for the window. Re-run after changing the code.
$repo = $PSScriptRoot
Set-Location $repo
& python -m pip install --quiet pyinstaller pywebview
Get-Process NuzlockeTracker -ErrorAction SilentlyContinue | Stop-Process -Force

$app = Join-Path $repo "app"
& python -m PyInstaller --noconfirm --clean --windowed --name NuzlockeTracker `
    --icon (Join-Path $app "ui\icon.ico") `
    --paths $app `
    --add-data "$(Join-Path $app 'ui');ui" `
    --add-data "$(Join-Path $app 'data');data" `
    --distpath (Join-Path $repo "dist") `
    --workpath (Join-Path $repo "build\pyinstaller") `
    --specpath (Join-Path $repo "build") `
    (Join-Path $app "main.py")
if ($LASTEXITCODE -ne 0) { Write-Error "PyInstaller build failed"; exit 1 }

$exe = Join-Path $repo "dist\NuzlockeTracker\NuzlockeTracker.exe"
$lnk = Join-Path ([Environment]::GetFolderPath("Desktop")) "Nuzlocke Tracker.lnk"
$sc = (New-Object -ComObject WScript.Shell).CreateShortcut($lnk)
$sc.TargetPath = $exe
$sc.Arguments = ""
$sc.WorkingDirectory = Split-Path $exe
$sc.IconLocation = "$exe,0"
$sc.Description = "Drayano Nuzlocke Tracker"
$sc.Save()
Write-Output "Built $exe"
Write-Output "Shortcut: $lnk"
