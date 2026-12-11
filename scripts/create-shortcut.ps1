$ErrorActionPreference = 'Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)
if ($env:OS -ne 'Windows_NT') { throw 'Create the shortcut on Windows.' }

# Prefer the project venv so numpy/Pillow are available; fall back to any
# pythonw.exe on PATH (windowless interpreter, no console flash).
$Pythonw = Join-Path $PWD '.venv\Scripts\pythonw.exe'
if (-not (Test-Path -LiteralPath $Pythonw)) {
    $found = Get-Command pythonw.exe -ErrorAction SilentlyContinue
    if (-not $found) {
        throw 'pythonw.exe not found. Run the install steps in README section 1 first (python -m venv .venv).'
    }
    $Pythonw = $found.Source
    Write-Warning "No .venv\Scripts\pythonw.exe; using PATH instead: $Pythonw"
}

$Desktop = [Environment]::GetFolderPath('Desktop')
$ShortcutPath = Join-Path $Desktop 'AutoGC.lnk'
$Shell = New-Object -ComObject WScript.Shell
$Shortcut = $Shell.CreateShortcut($ShortcutPath)
$Shortcut.TargetPath = $Pythonw
$Shortcut.Arguments = 'gui.py'
$Shortcut.WorkingDirectory = $PWD.Path
$Shortcut.Description = 'AutoGC - Grow Castle Assistant'
$Shortcut.WindowStyle = 1
$Packaged = Join-Path $PWD 'dist\AutoGC\AutoGC.exe'
if (Test-Path -LiteralPath $Packaged) {
    $Shortcut.IconLocation = "$Packaged,0"
} else {
    $Shortcut.IconLocation = "$Pythonw,0"
}
$Shortcut.Save()

Write-Host "Shortcut created: $ShortcutPath"
Write-Host "Target: `"$Pythonw`" gui.py"
Write-Host 'Double-click it to open the GUI with no terminal window.'
