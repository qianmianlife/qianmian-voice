Set fso = CreateObject("Scripting.FileSystemObject")
rootDir = fso.GetParentFolderName(WScript.ScriptFullName)
pythonw = rootDir & "\.venv\Scripts\pythonw.exe"
If Not fso.FileExists(pythonw) Then
    MsgBox "Python virtual environment (.venv\Scripts\pythonw.exe) was not found." & vbCrLf & vbCrLf & "Please create .venv and run: pip install -e "".[dev]""", vbExclamation, "QianmianVoice"
    WScript.Quit 1
End If
Set WshShell = CreateObject("WScript.Shell")
WshShell.CurrentDirectory = rootDir
Set env = WshShell.Environment("Process")
env("PYTHONPATH") = rootDir & "\src"
WshShell.Run """" & pythonw & """ -m voice_typist", 0, False
