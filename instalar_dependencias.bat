@echo off
setlocal EnableExtensions EnableDelayedExpansion
chcp 65001 >nul
title INSTALADOR - SOLICITACAO MATERIAIS
cd /d "%~dp0"

 echo.
echo ============================================================
echo       INSTALADOR - SOLICITACAO MATERIAIS V1.6.28
echo ============================================================
echo.

:: 1. VERIFICAR MICROSOFT EDGE
 echo [1/5] VERIFICANDO MICROSOFT EDGE...
set "EDGE_EXE="
for %%P in (
  "%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"
  "%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"
  "%LOCALAPPDATA%\Microsoft\Edge\Application\msedge.exe"
) do if not defined EDGE_EXE if exist "%%~P" set "EDGE_EXE=%%~P"
if not defined EDGE_EXE for /f "delims=" %%P in ('where msedge.exe 2^>nul') do if not defined EDGE_EXE set "EDGE_EXE=%%P"

if defined EDGE_EXE (
  echo [OK] Microsoft Edge encontrado: "!EDGE_EXE!"
) else (
  echo [AVISO] Microsoft Edge nao encontrado.
  where winget >nul 2>&1
  if errorlevel 1 (
    echo [ERRO] O Edge nao esta instalado e o winget nao esta disponivel.
    echo Instale o Microsoft Edge e execute este instalador novamente.
    goto :FALHA
  )
  echo Instalando Microsoft Edge...
  winget install --id Microsoft.Edge --exact --silent --accept-package-agreements --accept-source-agreements
  if errorlevel 1 (
    echo [ERRO] Nao foi possivel instalar o Microsoft Edge.
    goto :FALHA
  )
  for %%P in (
    "%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"
    "%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"
    "%LOCALAPPDATA%\Microsoft\Edge\Application\msedge.exe"
  ) do if not defined EDGE_EXE if exist "%%~P" set "EDGE_EXE=%%~P"
  if not defined EDGE_EXE (
    echo [ERRO] Instalacao do Edge nao confirmada. Reinicie e tente novamente.
    goto :FALHA
  )
  echo [OK] Microsoft Edge instalado.
)

:: 2. LOCALIZAR PYTHON
 echo.
echo [2/5] VERIFICANDO PYTHON...
set "PYTHON_CMD="
where py >nul 2>&1
if not errorlevel 1 (
  py -3 -c "import sys; print(sys.executable)" >nul 2>&1
  if not errorlevel 1 set "PYTHON_CMD=py -3"
)
if not defined PYTHON_CMD (
  where python >nul 2>&1
  if not errorlevel 1 (
    python -c "import sys; print(sys.executable)" >nul 2>&1
    if not errorlevel 1 set "PYTHON_CMD=python"
  )
)
if not defined PYTHON_CMD (
  echo [AVISO] Python nao encontrado. Tentando instalar Python 3.14 pelo winget...
  where winget >nul 2>&1
  if errorlevel 1 (
    echo [ERRO] Instale Python 3.13 ou 3.14 e execute novamente.
    goto :FALHA
  )
  winget install --id Python.Python.3.14 --exact --scope user --silent --accept-package-agreements --accept-source-agreements
  if errorlevel 1 (
    echo [ERRO] Nao foi possivel instalar o Python.
    goto :FALHA
  )
  set "PATH=%LOCALAPPDATA%\Programs\Python\Python314;%LOCALAPPDATA%\Programs\Python\Python314\Scripts;%PATH%"
  where py >nul 2>&1
  if not errorlevel 1 set "PYTHON_CMD=py -3"
  if not defined PYTHON_CMD (
    where python >nul 2>&1
    if not errorlevel 1 set "PYTHON_CMD=python"
  )
  if not defined PYTHON_CMD (
    echo [ERRO] Python instalado, mas nao localizado nesta sessao. Feche e abra o instalador novamente.
    goto :FALHA
  )
)
echo [OK] Python localizado.
%PYTHON_CMD% --version

:: 3. GARANTIR PIP ATUALIZADO
 echo.
echo [3/5] VERIFICANDO GERENCIADOR DE PACOTES...
%PYTHON_CMD% -m pip --version >nul 2>&1
if errorlevel 1 (
  %PYTHON_CMD% -m ensurepip --upgrade
  if errorlevel 1 (
    echo [ERRO] Nao foi possivel habilitar o pip.
    goto :FALHA
  )
) else (
  echo [OK] pip ja esta instalado. Etapa ignorada.
)

:: 4. INSTALAR SOMENTE DEPENDENCIAS AUSENTES
 echo.
echo [4/5] VERIFICANDO DEPENDENCIAS DO PROJETO...
%PYTHON_CMD% -c "import importlib.util,subprocess,sys; deps=[('flask','Flask'),('flask_cors','flask-cors'),('openpyxl','openpyxl'),('selenium','selenium'),('win32com','pywin32'),('pythoncom','pywin32')]; missing=[]; [print('[OK] '+pkg+' ja instalado.') if importlib.util.find_spec(mod) else (print('[FALTA] '+pkg), missing.append(pkg)) for mod,pkg in deps]; packages=list(dict.fromkeys(missing)); print('\nInstalando: '+', '.join(packages)) if packages else print('\nTodas as dependencias ja estao instaladas.'); sys.exit(subprocess.call([sys.executable,'-m','pip','install',*packages]) if packages else 0)"
if errorlevel 1 (
  echo [ERRO] Falha ao instalar uma ou mais dependencias.
  goto :FALHA
)

:: PASTAS DE EXECUCAO
if not exist "edge" mkdir "edge"
if not exist "log" mkdir "log"
if not exist "atd" mkdir "atd"
if not exist "txt" mkdir "txt"


:: 5. CRIAR ATALHO NA AREA DE TRABALHO
echo.
echo [5/5] CONFIGURANDO ATALHO DA FERRAMENTA...
for %%I in ("%~dp0.") do set "PROJECT_ROOT=%%~fI"

:: O inicializador fica na raiz, junto deste instalador.
set "VBS_ALVO=%PROJECT_ROOT%\solicitar.vbs"

if not defined VBS_ALVO if exist "%PROJECT_ROOT%\solicitar.vbs" set "VBS_ALVO=%PROJECT_ROOT%\solicitar.vbs"
if not defined VBS_ALVO if exist "%PROJECT_ROOT%\EQTL.vbs" set "VBS_ALVO=%PROJECT_ROOT%\EQTL.vbs"
if not defined VBS_ALVO if exist "%PROJECT_ROOT%\templates\EQTL.vbs" set "VBS_ALVO=%PROJECT_ROOT%\templates\EQTL.vbs"

if not defined VBS_ALVO (
  echo [ERRO] Nenhum arquivo VBS de inicializacao foi encontrado.
  echo Verifique se solicitar.vbs esta na mesma pasta deste instalador.
) else (
  echo [OK] Inicializador localizado: "%VBS_ALVO%"
  set "ICONE_PNG=%PROJECT_ROOT%\templates\solicitar.png"
  set "ICONE_ICO=%PROJECT_ROOT%\templates\solicitar.ico"
  if not exist "%PROJECT_ROOT%\templates" mkdir "%PROJECT_ROOT%\templates"

  if not exist "%ICONE_ICO%" (
    echo Preparando icone...
    powershell -NoProfile -ExecutionPolicy Bypass -EncodedCommand CgAkAEUAcgByAG8AcgBBAGMAdABpAG8AbgBQAHIAZQBmAGUAcgBlAG4AYwBlAD0AJwBTAHQAbwBwACcACgB0AHIAeQAgAHsACgAgACAAaQBmACAAKAAhACgAVABlAHMAdAAtAFAAYQB0AGgAIAAtAEwAaQB0AGUAcgBhAGwAUABhAHQAaAAgACQAZQBuAHYAOgBJAEMATwBOAEUAXwBJAEMATwApACkAIAB7AAoAIAAgACAAIABJAG4AdgBvAGsAZQAtAFcAZQBiAFIAZQBxAHUAZQBzAHQAIAAtAFUAcwBlAEIAYQBzAGkAYwBQAGEAcgBzAGkAbgBnACAALQBVAHIAaQAgACcAaAB0AHQAcABzADoALwAvAGMAZABuAC0AaQBjAG8AbgBzAC0AcABuAGcALgBmAGwAYQB0AGkAYwBvAG4ALgBjAG8AbQAvADUAMQAyAC8AMQAzADgALwAxADMAOAA4ADQAOQAuAHAAbgBnACcAIAAtAE8AdQB0AEYAaQBsAGUAIAAkAGUAbgB2ADoASQBDAE8ATgBFAF8AUABOAEcACgAgACAAIAAgAEEAZABkAC0AVAB5AHAAZQAgAC0AQQBzAHMAZQBtAGIAbAB5AE4AYQBtAGUAIABTAHkAcwB0AGUAbQAuAEQAcgBhAHcAaQBuAGcACgAgACAAIAAgACQAaQBtAGcAPQBbAFMAeQBzAHQAZQBtAC4ARAByAGEAdwBpAG4AZwAuAEkAbQBhAGcAZQBdADoAOgBGAHIAbwBtAEYAaQBsAGUAKAAkAGUAbgB2ADoASQBDAE8ATgBFAF8AUABOAEcAKQAKACAAIAAgACAAdAByAHkAIAB7AAoAIAAgACAAIAAgACAAJABiAG0AcAA9AE4AZQB3AC0ATwBiAGoAZQBjAHQAIABTAHkAcwB0AGUAbQAuAEQAcgBhAHcAaQBuAGcALgBCAGkAdABtAGEAcAAoADIANQA2ACwAMgA1ADYAKQAKACAAIAAgACAAIAAgACQAZwA9AFsAUwB5AHMAdABlAG0ALgBEAHIAYQB3AGkAbgBnAC4ARwByAGEAcABoAGkAYwBzAF0AOgA6AEYAcgBvAG0ASQBtAGEAZwBlACgAJABiAG0AcAApAAoAIAAgACAAIAAgACAAdAByAHkAIAB7ACAAJABnAC4ARAByAGEAdwBJAG0AYQBnAGUAKAAkAGkAbQBnACwAMAAsADAALAAyADUANgAsADIANQA2ACkAIAB9ACAAZgBpAG4AYQBsAGwAeQAgAHsAIAAkAGcALgBEAGkAcwBwAG8AcwBlACgAKQAgAH0ACgAgACAAIAAgACAAIAAkAGgAPQAkAGIAbQBwAC4ARwBlAHQASABpAGMAbwBuACgAKQAKACAAIAAgACAAIAAgACQAaQBjAG8APQBbAFMAeQBzAHQAZQBtAC4ARAByAGEAdwBpAG4AZwAuAEkAYwBvAG4AXQA6ADoARgByAG8AbQBIAGEAbgBkAGwAZQAoACQAaAApAAoAIAAgACAAIAAgACAAJABmAHMAPQBbAFMAeQBzAHQAZQBtAC4ASQBPAC4ARgBpAGwAZQBdADoAOgBDAHIAZQBhAHQAZQAoACQAZQBuAHYAOgBJAEMATwBOAEUAXwBJAEMATwApAAoAIAAgACAAIAAgACAAdAByAHkAIAB7ACAAJABpAGMAbwAuAFMAYQB2AGUAKAAkAGYAcwApACAAfQAgAGYAaQBuAGEAbABsAHkAIAB7ACAAJABmAHMALgBEAGkAcwBwAG8AcwBlACgAKQA7ACAAJABpAGMAbwAuAEQAaQBzAHAAbwBzAGUAKAApADsAIAAkAGIAbQBwAC4ARABpAHMAcABvAHMAZQAoACkAIAB9AAoAIAAgACAAIAB9ACAAZgBpAG4AYQBsAGwAeQAgAHsAIAAkAGkAbQBnAC4ARABpAHMAcABvAHMAZQAoACkAIAB9AAoAIAAgAH0ACgAgACAAaQBmACAAKAAhACgAVABlAHMAdAAtAFAAYQB0AGgAIAAtAEwAaQB0AGUAcgBhAGwAUABhAHQAaAAgACQAZQBuAHYAOgBJAEMATwBOAEUAXwBJAEMATwApACkAIAB7ACAAdABoAHIAbwB3ACAAJwBBAHIAcQB1AGkAdgBvACAASQBDAE8AIABuAGEAbwAgAGYAbwBpACAAZwBlAHIAYQBkAG8AJwAgAH0ACgAgACAAVwByAGkAdABlAC0ASABvAHMAdAAgACgAJwBbAE8ASwBdACAASQBjAG8AbgBlACAAZABpAHMAcABvAG4AaQB2AGUAbAA6ACAAJwArACQAZQBuAHYAOgBJAEMATwBOAEUAXwBJAEMATwApAAoAfQAgAGMAYQB0AGMAaAAgAHsAIABXAHIAaQB0AGUALQBIAG8AcwB0ACAAKAAnAFsAQQBWAEkAUwBPAF0AIABJAGMAbwBuAGUAIABpAG4AZABpAHMAcABvAG4AaQB2AGUAbAA6ACAAJwArACQAXwAuAEUAeABjAGUAcAB0AGkAbwBuAC4ATQBlAHMAcwBhAGcAZQApADsAIABlAHgAaQB0ACAAMQAgAH0ACgA=
    if errorlevel 1 echo [AVISO] O atalho sera criado com o icone padrao.
  )

  powershell -NoProfile -ExecutionPolicy Bypass -EncodedCommand CgAkAEUAcgByAG8AcgBBAGMAdABpAG8AbgBQAHIAZQBmAGUAcgBlAG4AYwBlAD0AJwBTAHQAbwBwACcACgAkAHQAYQByAGcAZQB0AD0AJABlAG4AdgA6AFYAQgBTAF8AQQBMAFYATwAKACQAcgBvAG8AdAA9ACQAZQBuAHYAOgBQAFIATwBKAEUAQwBUAF8AUgBPAE8AVAAKACQAZABlAHMAawB0AG8AcAA9AFsARQBuAHYAaQByAG8AbgBtAGUAbgB0AF0AOgA6AEcAZQB0AEYAbwBsAGQAZQByAFAAYQB0AGgAKAAnAEQAZQBzAGsAdABvAHAAJwApAAoAaQBmACAAKABbAHMAdAByAGkAbgBnAF0AOgA6AEkAcwBOAHUAbABsAE8AcgBXAGgAaQB0AGUAUwBwAGEAYwBlACgAJABkAGUAcwBrAHQAbwBwACkAKQAgAHsAIAB0AGgAcgBvAHcAIAAnAFAAYQBzAHQAYQAgAGQAYQAgAEEAcgBlAGEAIABkAGUAIABUAHIAYQBiAGEAbABoAG8AIABuAGEAbwAgAGwAbwBjAGEAbABpAHoAYQBkAGEAJwAgAH0ACgBpAGYAIAAoACEAKABUAGUAcwB0AC0AUABhAHQAaAAgAC0ATABpAHQAZQByAGEAbABQAGEAdABoACAAJAB0AGEAcgBnAGUAdAApACkAIAB7ACAAdABoAHIAbwB3ACAAKAAnAEkAbgBpAGMAaQBhAGwAaQB6AGEAZABvAHIAIABuAGEAbwAgAGUAbgBjAG8AbgB0AHIAYQBkAG8AOgAgACcAKwAkAHQAYQByAGcAZQB0ACkAIAB9AAoAJABsAGkAbgBrAD0ASgBvAGkAbgAtAFAAYQB0AGgAIAAkAGQAZQBzAGsAdABvAHAAIAAnAFMATwBMAEkAQwBJAFQAQQBDAEEATwAgAE0AQQBUAEUAUgBJAEEASQBTAC4AbABuAGsAJwAKACQAdwBzAD0ATgBlAHcALQBPAGIAagBlAGMAdAAgAC0AQwBvAG0ATwBiAGoAZQBjAHQAIABXAFMAYwByAGkAcAB0AC4AUwBoAGUAbABsAAoAJABzAGMAPQAkAHcAcwAuAEMAcgBlAGEAdABlAFMAaABvAHIAdABjAHUAdAAoACQAbABpAG4AawApAAoAJABzAGMALgBUAGEAcgBnAGUAdABQAGEAdABoAD0AKABKAG8AaQBuAC0AUABhAHQAaAAgACQAZQBuAHYAOgBXAEkATgBEAEkAUgAgACcAUwB5AHMAdABlAG0AMwAyAFwAdwBzAGMAcgBpAHAAdAAuAGUAeABlACcAKQAKACQAcwBjAC4AQQByAGcAdQBtAGUAbgB0AHMAPQAnACIAJwArACQAdABhAHIAZwBlAHQAKwAnACIAJwAKACQAcwBjAC4AVwBvAHIAawBpAG4AZwBEAGkAcgBlAGMAdABvAHIAeQA9ACQAcgBvAG8AdAAKAGkAZgAgACgAVABlAHMAdAAtAFAAYQB0AGgAIAAtAEwAaQB0AGUAcgBhAGwAUABhAHQAaAAgACQAZQBuAHYAOgBJAEMATwBOAEUAXwBJAEMATwApACAAewAgACQAcwBjAC4ASQBjAG8AbgBMAG8AYwBhAHQAaQBvAG4APQAkAGUAbgB2ADoASQBDAE8ATgBFAF8ASQBDAE8AKwAnACwAMAAnACAAfQAKAGUAbABzAGUAIAB7ACAAJABzAGMALgBJAGMAbwBuAEwAbwBjAGEAdABpAG8AbgA9ACQAdABhAHIAZwBlAHQAKwAnACwAMAAnACAAfQAKACQAcwBjAC4ARABlAHMAYwByAGkAcAB0AGkAbwBuAD0AJwBFAHgAZQBjAHUAdABhAHIAIABTAE8ATABJAEMASQBUAEEAQwBBAE8AIABNAEEAVABFAFIASQBBAEkAUwAnAAoAJABzAGMALgBTAGEAdgBlACgAKQAKAGkAZgAgACgAIQAoAFQAZQBzAHQALQBQAGEAdABoACAALQBMAGkAdABlAHIAYQBsAFAAYQB0AGgAIAAkAGwAaQBuAGsAKQApACAAewAgAHQAaAByAG8AdwAgACcATwAgAFcAaQBuAGQAbwB3AHMAIABuAGEAbwAgAGMAbwBuAGYAaQByAG0AbwB1ACAAYQAgAGMAcgBpAGEAYwBhAG8AIABkAG8AIABhAHQAYQBsAGgAbwAnACAAfQAKAFcAcgBpAHQAZQAtAEgAbwBzAHQAIAAoACcAWwBPAEsAXQAgAEEAdABhAGwAaABvACAAYwByAGkAYQBkAG8AIABlAG0AOgAgACcAKwAkAGwAaQBuAGsAKQAKAA==
  if errorlevel 1 (
    echo [ERRO] Falha ao criar o atalho na Area de Trabalho.
  ) else (
    echo [OK] Atalho SOLICITACAO MATERIAIS criado.
  )
)

echo.
echo ============================================================
echo [CONCLUIDO] AMBIENTE PREPARADO COM SUCESSO.
echo O que ja estava instalado foi mantido; somente itens ausentes foram instalados.
echo ============================================================
echo.
pause
exit /b 0

:FALHA
echo.
echo ============================================================
echo INSTALACAO INTERROMPIDA. CORRIJA O ITEM INFORMADO E TENTE NOVAMENTE.
echo ============================================================
echo.
pause
exit /b 1
