@echo off
setlocal enabledelayedexpansion
chcp 65001 >nul 2>&1

set "APP_DIR=%~dp0"
if "%APP_DIR:~0,2%"=="\\" (
    echo ========================================================================
    echo   AVISO: Pasta em caminho de rede ou WSL ^(%APP_DIR%^)
    echo ========================================================================
    echo.
    echo O prompt de comando do Windows ^(cmd.exe^) nao consegue instalar ou criar
    echo ambiente Python dentro de pastas de rede ou \\wsl.localhost\...
    echo.
    echo Como abrir corretamente:
    echo   1^) No Windows: copie a pasta do aplicativo para uma pasta local
    echo      ^(ex.: C:\DicionarioOrtologia ou Area de Trabalho^) e de duplo-clique la.
    echo   2^) No WSL/Linux: abra o terminal Ubuntu e rode:
    echo      bash abrir_dicionario.sh
    echo.
    pause
    exit /b 1
)

cd /d "%APP_DIR%"

set "PORT=%~1"
if "%PORT%"=="" set "PORT=8765"

echo ========================================================================
echo   Dicionario de Ortologia Fungica v1.0 — Instalador e Inicializacao
echo ========================================================================
echo.

if exist ".venv\Scripts\python.exe" goto RUN_APP

echo [1/3] Primeira execucao detectada: preparando ambiente isolado ^(.venv^)...
echo       ^(Nenhuma alteracao global no Windows nem permissao de administrador.^)
echo.

set "SYS_PY="
where py >nul 2>&1
if %errorlevel%==0 (
    py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
    if !errorlevel!==0 set "SYS_PY=py -3"
)

if "%SYS_PY%"=="" (
    where python >nul 2>&1
    if !errorlevel!==0 (
        python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
        if !errorlevel!==0 set "SYS_PY=python"
    )
)

if not "%SYS_PY%"=="" (
    echo [OK] Python 3.10+ detectado no sistema ^(%SYS_PY%^). Criando .venv...
    %SYS_PY% -m venv .venv
    if errorlevel 1 goto USE_UV
    echo [2/3] Instalando bibliotecas Python ^(FastAPI, Pandas, OpenPyXL, HTTPX^)...
    ".venv\Scripts\python.exe" -m pip install --upgrade pip >nul 2>&1
    ".venv\Scripts\python.exe" -m pip install -e .
    if errorlevel 1 goto INSTALL_ERR
    goto RUN_APP
)

:USE_UV
echo [INFO] Python 3.10+ nao encontrado no PATH.
echo        Baixando Python 3.12 portatil automaticamente via uv ^(Astral^) em .tools\...
if not exist ".tools" mkdir ".tools"
if not exist ".tools\uv.exe" (
    powershell -NoProfile -ExecutionPolicy Bypass -Command "$ProgressPreference='SilentlyContinue'; $zip='.tools\uv.zip'; Invoke-WebRequest -Uri 'https://github.com/astral-sh/uv/releases/latest/download/uv-x86_64-pc-windows-msvc.zip' -OutFile $zip; Expand-Archive -Path $zip -DestinationPath '.tools' -Force; Remove-Item $zip -Force"
    if not exist ".tools\uv.exe" (
        echo [ERRO] Nao foi possivel baixar o uv portatil ^(verifique sua conexao com a internet^).
        echo        Alternativa: instale o Python 3.12 em https://www.python.org/downloads/
        goto END_PAUSE
    )
)

echo [2/3] Criando ambiente Python 3.12 portatil e instalando dependencias...
set "UV_PYTHON_INSTALL_DIR=%APP_DIR%.tools\python"
set "UV_CACHE_DIR=%APP_DIR%.tools\cache"
".tools\uv.exe" venv --python 3.12 .venv
if errorlevel 1 goto INSTALL_ERR
".tools\uv.exe" pip install --python ".venv\Scripts\python.exe" -e .
if errorlevel 1 goto INSTALL_ERR

:RUN_APP
echo.
echo [3/3] Abrindo o Dicionario de Ortologia na porta %PORT%...
echo       O navegador abrira automaticamente em http://127.0.0.1:%PORT%
echo.
".venv\Scripts\python.exe" abrir_dicionario.py %PORT%
if errorlevel 1 goto END_PAUSE
goto EOF

:INSTALL_ERR
echo.
echo [ERRO] Falha durante a instalacao das bibliotecas Python.
echo        Verifique sua conexao com a internet e tente executar novamente.

:END_PAUSE
echo.
pause

:EOF
endlocal
