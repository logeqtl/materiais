Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
base = fso.GetParentFolderName(WScript.ScriptFullName)

' Localiza uma instalação Python real. Não seleciona aliases da Microsoft Store.
pythonPath = ""
localApp = shell.ExpandEnvironmentStrings("%LOCALAPPDATA%")
programFiles = shell.ExpandEnvironmentStrings("%ProgramFiles%")
programFilesX86 = shell.ExpandEnvironmentStrings("%ProgramFiles(x86)%")

versoes = Array("Python314", "Python313", "Python312", "Python311")
For Each versao In versoes
    candidatos = Array( _
        fso.BuildPath(localApp, "Programs\Python\" & versao & "\pythonw.exe"), _
        fso.BuildPath(programFiles, versao & "\pythonw.exe"), _
        fso.BuildPath(programFilesX86, versao & "\pythonw.exe"), _
        "C:\" & versao & "\pythonw.exe" _
    )
    For Each candidate In candidatos
        If fso.FileExists(candidate) Then
            On Error Resume Next
            tamanho = fso.GetFile(candidate).Size
            If Err.Number = 0 And tamanho > 50000 Then pythonPath = candidate
            Err.Clear
            On Error GoTo 0
            If pythonPath <> "" Then Exit For
        End If
    Next
    If pythonPath <> "" Then Exit For
Next

If pythonPath = "" Then
    pathValue = shell.ExpandEnvironmentStrings("%PATH%")
    For Each pasta In Split(pathValue, ";")
        pasta = Trim(pasta)
        If Len(pasta) >= 2 Then
            If Left(pasta, 1) = Chr(34) And Right(pasta, 1) = Chr(34) Then
                pasta = Mid(pasta, 2, Len(pasta) - 2)
            End If
        End If
        ' WindowsApps contém aliases que podem abrir a Microsoft Store.
        If pasta <> "" And InStr(1, pasta, "WindowsApps", vbTextCompare) = 0 Then
            candidate = fso.BuildPath(pasta, "pythonw.exe")
            If fso.FileExists(candidate) Then
                On Error Resume Next
                tamanho = fso.GetFile(candidate).Size
                If Err.Number = 0 And tamanho > 50000 Then pythonPath = candidate
                Err.Clear
                On Error GoTo 0
                If pythonPath <> "" Then Exit For
            End If
        End If
    Next
End If

If pythonPath = "" Then
    MsgBox "Não foi encontrada uma instalação real do Python 3.11, 3.12, 3.13 ou 3.14 (pythonw.exe). Execute instalar_dependencias.bat e tente novamente.", vbExclamation, "Equatorial BI"
    WScript.Quit 1
End If

scriptPath = fso.BuildPath(fso.BuildPath(base, "py"), "servidor.py")
If Not fso.FileExists(scriptPath) Then
    MsgBox "Arquivo do servidor não encontrado:" & vbCrLf & scriptPath, vbCritical, "Equatorial BI"
    WScript.Quit 1
End If

' Registra o executável escolhido para facilitar diagnóstico sem abrir console.
logDir = fso.BuildPath(base, "log")
On Error Resume Next
If Not fso.FolderExists(logDir) Then fso.CreateFolder(logDir)
Set logFile = fso.OpenTextFile(fso.BuildPath(logDir, "launcher.log"), 8, True)
If Err.Number = 0 Then
    logFile.WriteLine Now & " | PYTHONW=" & pythonPath & " | SCRIPT=" & scriptPath
    logFile.Close
End If
Err.Clear
On Error GoTo 0

shell.CurrentDirectory = base
comando = Chr(34) & pythonPath & Chr(34) & " " & Chr(34) & scriptPath & Chr(34)
' pythonw.exe + janela oculta do WScript: nenhum console é criado pelo inicializador.
shell.Run comando, 0, False
