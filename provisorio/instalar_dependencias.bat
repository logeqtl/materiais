@echo off
setlocal EnableExtensions EnableDelayedExpansion
chcp 65001 >nul
title INSTALADOR - SOLICITACAO MATERIAIS
cd /d "%~dp0"

 echo.
echo ============================================================
echo       INSTALADOR - SOLICITACAO MATERIAIS V1.6.30 PLAYWRIGHT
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
set "PYTHON_EXE="

:: Usa a mesma ordem do solicitar.vbs para instalar no Python que realmente abre o painel.
for %%P in (
  "%LOCALAPPDATA%\Programs\Python\Python314\python.exe"
  "%ProgramFiles%\Python314\python.exe"
  "%ProgramFiles(x86)%\Python314\python.exe"
  "C:\Python314\python.exe"
  "%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
  "%ProgramFiles%\Python313\python.exe"
  "%ProgramFiles(x86)%\Python313\python.exe"
  "C:\Python313\python.exe"
  "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
  "%ProgramFiles%\Python312\python.exe"
  "%ProgramFiles(x86)%\Python312\python.exe"
  "C:\Python312\python.exe"
  "%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
  "%ProgramFiles%\Python311\python.exe"
  "%ProgramFiles(x86)%\Python311\python.exe"
  "C:\Python311\python.exe"
) do if not defined PYTHON_EXE if exist "%%~P" set "PYTHON_EXE=%%~P"

:: Fallback pelo PATH, usando o mesmo pythonw.exe que o solicitar.vbs localizaria.
if not defined PYTHON_EXE (
  for /f "delims=" %%P in ('where pythonw.exe 2^>nul') do if not defined PYTHON_EXE if exist "%%~dpPpython.exe" set "PYTHON_EXE=%%~dpPpython.exe"
)

if not defined PYTHON_EXE (
  echo [AVISO] Python nao encontrado. Tentando instalar Python 3.14 pelo winget...
  where winget >nul 2>&1
  if errorlevel 1 (
    echo [ERRO] Instale Python 3.11, 3.12, 3.13 ou 3.14 e execute novamente.
    goto :FALHA
  )
  winget install --id Python.Python.3.14 --exact --scope user --silent --accept-package-agreements --accept-source-agreements
  if errorlevel 1 (
    echo [ERRO] Nao foi possivel instalar o Python.
    goto :FALHA
  )
  set "PYTHON_EXE=%LOCALAPPDATA%\Programs\Python\Python314\python.exe"
)

if not exist "%PYTHON_EXE%" (
  echo [ERRO] O Python selecionado pelo instalador nao foi encontrado: "%PYTHON_EXE%"
  goto :FALHA
)
echo [OK] Python localizado: "%PYTHON_EXE%"
"%PYTHON_EXE%" --version

:: 3. GARANTIR PIP ATUALIZADO
 echo.
echo [3/5] VERIFICANDO GERENCIADOR DE PACOTES...
"%PYTHON_EXE%" -m pip --version >nul 2>&1
if errorlevel 1 (
  "%PYTHON_EXE%" -m ensurepip --upgrade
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
"%PYTHON_EXE%" -c "import importlib.util,subprocess,sys; deps=[('flask','Flask'),('flask_cors','flask-cors'),('openpyxl','openpyxl'),('playwright','playwright'),('win32com','pywin32'),('pythoncom','pywin32')]; missing=[]; [print('[OK] '+pkg+' ja instalado.') if importlib.util.find_spec(mod) else (print('[FALTA] '+pkg), missing.append(pkg)) for mod,pkg in deps]; packages=list(dict.fromkeys(missing)); print('\nInstalando: '+', '.join(packages)) if packages else print('\nTodas as dependencias ja estao instaladas.'); sys.exit(subprocess.call([sys.executable,'-m','pip','install',*packages]) if packages else 0)"
if errorlevel 1 (
  echo [ERRO] Falha ao instalar uma ou mais dependencias.
  goto :FALHA
)
"%PYTHON_EXE%" -c "from playwright.sync_api import sync_playwright; from importlib.metadata import version; print('[OK] Playwright '+version('playwright')+' pronto para controlar o Microsoft Edge instalado.')"
if errorlevel 1 (
  echo [ERRO] Playwright foi listado como instalado, mas nao pode ser importado.
  goto :FALHA
)

:: PASTAS DE EXECUCAO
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
