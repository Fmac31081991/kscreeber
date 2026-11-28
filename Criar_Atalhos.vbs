' Cria atalhos com o icone do kscreeber para os dois arquivos de inicializacao.
' O Windows nao permite definir um icone dentro de .bat/.vbs; os atalhos .lnk
' sao a forma nativa de mostrar o logo do projeto no Explorer.
Option Explicit

Dim fso, shell, here, ico, lnkInstall, lnkStart, wscriptExe

Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
here = fso.GetParentFolderName(WScript.ScriptFullName)
ico = here & "\visual\kscreeber.ico"

If Not fso.FileExists(ico) Then
    WScript.Echo "Icone nao encontrado: " & ico
    WScript.Quit 1
End If

' Atalho para a primeira execucao (abre o terminal e instala as dependencias).
Set lnkInstall = shell.CreateShortcut(here & "\kscreeber - Instalar.lnk")
lnkInstall.TargetPath = here & "\Instalar_e_Iniciar.bat"
lnkInstall.WorkingDirectory = here
lnkInstall.IconLocation = ico & ",0"
lnkInstall.Description = "Primeira execucao: instala dependencias e inicia o kscreeber"
lnkInstall.WindowStyle = 1
lnkInstall.Save

' Atalho para o dia a dia (sem console, usa o pythonw do venv).
wscriptExe = shell.ExpandEnvironmentStrings("%SystemRoot%\System32\wscript.exe")
Set lnkStart = shell.CreateShortcut(here & "\kscreeber - Iniciar.lnk")
lnkStart.TargetPath = wscriptExe
lnkStart.Arguments = Chr(34) & here & "\Iniciar_kscreeber.vbs" & Chr(34)
lnkStart.WorkingDirectory = here
lnkStart.IconLocation = ico & ",0"
lnkStart.Description = "Inicia o kscreeber em segundo plano (bandeja do sistema)"
lnkStart.WindowStyle = 7
lnkStart.Save

Set lnkInstall = Nothing
Set lnkStart = Nothing
Set shell = Nothing
Set fso = Nothing
