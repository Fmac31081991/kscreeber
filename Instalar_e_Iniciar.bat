@echo off
setlocal
cd /d "%~dp0"

echo ============================================================
echo  kscreeber - instalacao da versao limpa (sem modelos)
echo ============================================================
echo.

rem ------------------------------------------------------------------
rem 1) Verifica o ambiente virtual. Se ele foi criado com Python 3.13+
rem    (inclusive 3.15), apaga e recria com 3.12/3.11/3.10.
rem ------------------------------------------------------------------
if not exist "venv\Scripts\python.exe" goto procurar_python

venv\Scripts\python.exe -c "import sys; raise SystemExit(0 if (3,10) <= sys.version_info[:2] <= (3,12) else 1)" >nul 2>nul
if not errorlevel 1 goto instalado

echo O ambiente virtual atual usa Python 3.13 ou superior.
echo Ele sera recriado com Python 3.12, 3.11 ou 3.10.
rmdir /s /q venv
if errorlevel 1 goto falha

:procurar_python
where py >nul 2>nul
if errorlevel 1 goto usar_python_direto

rem Nunca usar "py -3": ele escolhe a versao mais nova (3.15, por exemplo).
py -3.12 -c "import sys" >nul 2>nul
if not errorlevel 1 goto usar_py312
py -3.11 -c "import sys" >nul 2>nul
if not errorlevel 1 goto usar_py311
py -3.10 -c "import sys" >nul 2>nul
if not errorlevel 1 goto usar_py310
goto sem_python

:usar_py312
set "PY_LANC=py -3.12"
goto criar_venv

:usar_py311
set "PY_LANC=py -3.11"
goto criar_venv

:usar_py310
set "PY_LANC=py -3.10"
goto criar_venv

:usar_python_direto
python -c "import sys; raise SystemExit(0 if (3,10) <= sys.version_info[:2] <= (3,12) else 1)" >nul 2>nul
if errorlevel 1 goto sem_python
set "PY_LANC=python"
goto criar_venv

:criar_venv
echo Criando ambiente virtual com %PY_LANC% ...
%PY_LANC% -m venv venv
if errorlevel 1 goto falha
if not exist "venv\Scripts\python.exe" goto falha

:instalado
echo Instalando dependencias (sem DLLs CUDA, somente wheels)...
venv\Scripts\python.exe -m pip install --upgrade pip
if errorlevel 1 goto falha
venv\Scripts\python.exe -m pip install -r requirements_antigo.txt
if errorlevel 1 goto falha

echo.
echo Criando atalhos com o icone do kscreeber na pasta...
cscript //nologo "Criar_Atalhos.vbs" >nul 2>nul

echo.
echo Instalacao concluida. Iniciando o kscreeber...
echo Na primeira execucao o modelo sera baixado com barra de carregamento.
echo A barra fica animando e mostra OK quando termina.
echo Depois use o atalho "kscreeber - Iniciar.lnk" (icone do projeto).
start "" "Iniciar_kscreeber.vbs"
exit /b 0

:sem_python
echo.
echo ERRO: e necessario Python 3.10, 3.11 ou 3.12 (64-bit).
echo Python 3.13/3.14/3.15 nao tem wheels para estas versoes de
echo numpy/scipy/Pillow. O pip entao tenta compilar o SciPy do zero
echo e falha (erro do meson/pythran), como aconteceu aqui.
echo.
echo Instale o Python 3.12 em:
echo   https://www.python.org/downloads/release/python-3129/
echo Depois rode este arquivo novamente. O venv incompativel sera
echo apagado e recriado automaticamente.
pause
exit /b 1

:falha
echo.
echo Falha na instalacao. Verifique se o Python 3.10, 3.11 ou 3.12 (64-bit)
echo esta instalado e se ha conexao com a internet para baixar os pacotes.
pause
exit /b 1
