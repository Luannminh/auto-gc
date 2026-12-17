$ErrorActionPreference = 'Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)
if ($env:OS -ne 'Windows_NT') { throw 'Create the shortcut on Windows.' }

$Packaged = Join-Path $PWD 'dist\AutoGC\AutoGC.exe'
$HasPackagedApp = Test-Path -LiteralPath $Packaged
if (-not $HasPackagedApp) {
    # Prefer the project venv; fall back to any windowless Python on PATH.
    $Pythonw = Join-Path $PWD '.venv\Scripts\pythonw.exe'
    if (-not (Test-Path -LiteralPath $Pythonw)) {
        $found = Get-Command pythonw.exe -ErrorAction SilentlyContinue
        if (-not $found) {
            throw 'pythonw.exe not found. Run the install steps in README section 1 first (python -m venv .venv).'
        }
        $Pythonw = $found.Source
        Write-Warning "No .venv\Scripts\pythonw.exe; using PATH instead: $Pythonw"
    }
}

$Desktop = [Environment]::GetFolderPath('Desktop')
$ShortcutPath = Join-Path $Desktop 'AutoGC.lnk'
$Shell = New-Object -ComObject WScript.Shell
$Shortcut = $Shell.CreateShortcut($ShortcutPath)
if ($HasPackagedApp) {
    # Prefer the standalone app so Windows pins AutoGC, not generic Python.
    $Shortcut.TargetPath = $Packaged
    $Shortcut.Arguments = ''
    $Shortcut.WorkingDirectory = Split-Path -Parent $Packaged
    $Shortcut.IconLocation = "$Packaged,0"
} else {
    # Source-mode fallback stays console-free and uses AutoGC's explicit AppID.
    $Shortcut.TargetPath = $Pythonw
    $Shortcut.Arguments = 'gui.py'
    $Shortcut.WorkingDirectory = $PWD.Path
    $Shortcut.IconLocation = "$Pythonw,0"
}
$Shortcut.Description = 'AutoGC - Grow Castle Assistant'
$Shortcut.WindowStyle = 1
$Shortcut.Save()

Write-Host "Shortcut created: $ShortcutPath"
Write-Host "Target: $($Shortcut.TargetPath) $($Shortcut.Arguments)"
Write-Host 'Double-click it to open the GUI with no terminal window.'
