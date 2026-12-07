# Creates a "Nuzlocke Tracker" shortcut on the Desktop that launches the app without a console window.
$repo = $PSScriptRoot
$pythonw = (Get-Command pythonw -ErrorAction SilentlyContinue).Source
if (-not $pythonw) { Write-Error "pythonw not found - install Python 3.11+ first"; exit 1 }

& python -c "import webview" 2>$null
if ($LASTEXITCODE -ne 0) { & python -m pip install -r (Join-Path $repo "requirements.txt") }

$desktop = [Environment]::GetFolderPath("Desktop")
$lnk = Join-Path $desktop "Nuzlocke Tracker.lnk"
$shell = New-Object -ComObject WScript.Shell
$sc = $shell.CreateShortcut($lnk)
$sc.TargetPath = $pythonw
$sc.Arguments = "`"$(Join-Path $repo 'app\main.py')`""
$sc.WorkingDirectory = $repo
$sc.IconLocation = (Join-Path $repo "app\ui\icon.ico") + ",0"
$sc.Description = "Drayano Nuzlocke Tracker"
$sc.Save()
Write-Output "Created $lnk"
