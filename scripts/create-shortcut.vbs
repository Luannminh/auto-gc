' Creates the AutoGC desktop shortcut without showing a Command Prompt window.
Option Explicit
Dim shell, fso, scriptDir, psScript, command, result
Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
repoDir = fso.GetParentFolderName(scriptDir)
psScript = fso.BuildPath(scriptDir, "create-shortcut.ps1")
command = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File " & Chr(34) & psScript & Chr(34)
result = shell.Run(command, 0, True)
If result <> 0 Then
  MsgBox "Shortcut creation failed. Confirm that .venv is installed and requirements.txt was installed, then try again.",  vbExclamation, "AutoGC"
Else
  MsgBox "AutoGC shortcut created on your Desktop. Open it any time without Command Prompt.", vbInformation, "AutoGC"
End If
