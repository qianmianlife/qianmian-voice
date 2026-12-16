Set fso = CreateObject("Scripting.FileSystemObject")
rootDir = fso.GetParentFolderName(WScript.ScriptFullName)
launcher = rootDir & "\launch.vbs"
Set WshShell = CreateObject("WScript.Shell")
WshShell.Run "wscript.exe """ & launcher & """", 0, False
