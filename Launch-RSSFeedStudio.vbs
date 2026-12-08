Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
dir = fso.GetParentFolderName(WScript.ScriptFullName)
cmd = "pythonw.exe """ & dir & "\app\server.py"""
shell.Run cmd, 0, False
