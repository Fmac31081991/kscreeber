' kscreeber - launcher silencioso (sem janela preta de terminal)
' O caminho e derivado da propria localizacao do .vbs, entao funciona
' tanto no clique manual quanto no registro "Iniciar com o Windows".
Option Explicit

Dim fso, shell, here, pythonw, script

Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")

here = fso.GetParentFolderName(WScript.ScriptFullName)
pythonw = here & "\venv\Scripts\pythonw.exe"
script = here & "\main.py"

If Not fso.FileExists(pythonw) Then
    pythonw = here & "\venv\Scripts\python.exe"
End If

If Not fso.FileExists(pythonw) Then
    WScript.Quit 1
End If

shell.CurrentDirectory = here
shell.Run Chr(34) & pythonw & Chr(34) & " " & Chr(34) & script & Chr(34), 0, False

Set shell = Nothing
Set fso = Nothing
