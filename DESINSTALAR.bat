@echo off
setlocal enabledelayedexpansion
chcp 65001 >nul 2>&1

set "APP_DIR=%~dp0"
if "%APP_DIR:~0,2%"=="\\" (
    echo ========================================================================
    echo   AVISO: Pasta em caminho de rede ou WSL ^(%APP_DIR%^)
    echo ========================================================================
    echo.
    echo No WSL/Linux, execute pelo terminal Ubuntu:
    echo   bash desinstalar.sh
    echo.
    pause
    exit /b 1
)

cd /d "%APP_DIR%"

echo ========================================================================
echo   Dicionario de Ortologia Fungica — Desinstalador e Limpeza Segura
echo ========================================================================
echo.
echo IMPORTANTE: Feche a janela do aplicativo ^(se estiver aberta^) antes de continuar.
echo Este aplicativo e 100%% portatil: nada foi gravado no Registro ou no PATH do Windows.
echo.
echo Escolha uma opcao:
echo   [1] Limpar ambiente e bancos ^(RECOMENDADO — PRESERVA projetos\ e saidas\^)
echo       Remove .venv\, .tools\, work_species\, caches e TODOS os bancos data\*.sqlite
echo       ^(inclusive especies extras que voce tenha adicionado localmente^).
echo   [2] Limpeza TOTAL ^(APAGA tambem projetos\ e saidas\ — preparar para deletar a pasta^)
echo   [0] Cancelar ^(nao apaga nada^)
echo.
set /p "OP=Digite 1, 2 ou 0 e pressione Enter: "

if "%OP%"=="0" goto CANCELADO
if "%OP%"=="" goto CANCELADO
if "%OP%"=="1" goto LIMPAR_ENV
if "%OP%"=="2" goto CONFIRMAR_TOTAL

echo.
echo [AVISO] Opcao invalida. Nenhum arquivo foi removido.
goto FIM

:CONFIRMAR_TOTAL
echo.
echo ========================================================================
echo   ATENCAO: Isso vai apagar SEUS PROJETOS ^(projetos\^) e SAIDAS ^(saidas\^)!
echo ========================================================================
set /p "CONF=Para confirmar, digite exatamente APAGAR TUDO e pressione Enter: "
if /i not "%CONF%"=="APAGAR TUDO" goto CANCELADO

:LIMPAR_ENV
echo.
echo [1/2] Removendo ambiente Python, ferramentas portateis e bancos baixados...
if exist ".venv" (
    rmdir /s /q ".venv" 2>nul
    if exist ".venv" (
        echo [ERRO] Nao foi possivel apagar .venv\. Feche a janela do aplicativo e tente novamente!
        goto FIM
    )
)
if exist ".tools" rmdir /s /q ".tools" 2>nul
if exist "work_species" rmdir /s /q "work_species" 2>nul
if exist ".pytest_cache" rmdir /s /q ".pytest_cache" 2>nul
if exist "data\*.sqlite" del /f /q "data\*.sqlite" 2>nul
if exist "data\*.sqlite-wal" del /f /q "data\*.sqlite-wal" 2>nul
if exist "data\*.sqlite-shm" del /f /q "data\*.sqlite-shm" 2>nul
if exist "data\.installed_release.json" del /f /q "data\.installed_release.json" 2>nul
for /d /r "src" %%d in (__pycache__ *.egg-info) do if exist "%%d" rmdir /s /q "%%d" 2>nul

if "%OP%"=="2" (
    echo [2/2] Removendo projetos locais e arquivos de saida...
    if exist "projetos" rmdir /s /q "projetos" 2>nul
    if exist "saidas\figuras\*.svg" del /f /q "saidas\figuras\*.svg" 2>nul
    if exist "saidas\figuras\*.png" del /f /q "saidas\figuras\*.png" 2>nul
    if exist "saidas\tabelas\*.xlsx" del /f /q "saidas\tabelas\*.xlsx" 2>nul
    if exist "saidas\tabelas\*.tsv" del /f /q "saidas\tabelas\*.tsv" 2>nul
    if exist "saidas\tabelas\*.csv" del /f /q "saidas\tabelas\*.csv" 2>nul
    echo.
    echo [OK] Limpeza total concluida!
    echo      Para concluir a desinstalacao, basta apagar esta pasta no Windows Explorer.
) else (
    echo [2/2] Preservando seus dados em projetos\ e saidas\...
    echo.
    echo [OK] Ambiente e bancos removidos com sucesso!
    echo      Seus projetos e figuras/tabelas em projetos\ e saidas\ foram PRESERVADOS.
    echo      Para reinstalar do zero no futuro, basta dar duplo-clique em INSTALAR_E_ABRIR.bat.
)
goto FIM

:CANCELADO
echo.
echo Operacao cancelada. Nenhum arquivo foi alterado.

:FIM
echo.
pause
endlocal
