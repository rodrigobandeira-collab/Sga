@echo off
chcp 65001 >nul
title Instalador do Sincronizador MV

echo ==============================================
echo   Instalador do Sincronizador MV - SGC
echo ==============================================

:: Caminhos
set NSSM=C:\nssm\nssm.exe
set ROOT=C:\Solutions\Cirurgia
set PY=%ROOT%\venv\Scripts\python.exe
set SYNC=%ROOT%\sincronizar_mv.py

if not exist "%NSSM%" (
    echo ERRO: Nao encontrei o NSSM em C:\nssm
    echo Baixe em: https://nssm.cc/download
    pause
    exit /b
)

if not exist "%PY%" (
    echo ERRO: Python da venv nao encontrado:
    echo %PY%
    pause
    exit /b
)

if not exist "%SYNC%" (
    echo ERRO: sincronizar_mv.py nao encontrado:
    echo %SYNC%
    pause
    exit /b
)

echo.
echo ATENCAO: antes de iniciar o servico, rode uma vez:
echo   Script\migrar_origem_mv.sql
echo.

echo Instalando servico SGCSyncMV...

"%NSSM%" install SGCSyncMV "%PY%"
"%NSSM%" set SGCSyncMV AppDirectory "%ROOT%"
"%NSSM%" set SGCSyncMV AppParameters "%SYNC% --daemon"
"%NSSM%" set SGCSyncMV DisplayName "SGC - Sincronizador MV"
"%NSSM%" set SGCSyncMV Description "Traz as solicitacoes de cirurgia do PEP do MV para o SGC"
"%NSSM%" set SGCSyncMV Start SERVICE_AUTO_START
"%NSSM%" set SGCSyncMV AppStdout "%ROOT%\sincronizacao_mv.log"
"%NSSM%" set SGCSyncMV AppStderr "%ROOT%\sincronizacao_mv.log"

echo.
echo Servico instalado. Para iniciar:  nssm start SGCSyncMV
pause
