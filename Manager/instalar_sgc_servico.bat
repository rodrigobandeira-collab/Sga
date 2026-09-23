@echo off
chcp 65001 >nul
title 🚀 Instalador do Serviço SGC

echo ==============================================
echo   🚀 Instalador do Serviço SGC
echo ==============================================

:: Caminhos
set NSSM=C:\nssm\nssm.exe
set ROOT=C:\Solutions\Cirurgia
set PY=%ROOT%\venv\Scripts\python.exe
set APP=%ROOT%\app.py

:: Testar NSSM
if not exist "%NSSM%" (
    echo ❌ ERRO: Não encontrei o NSSM em C:\nssm
    echo Baixe em: https://nssm.cc/download
    pause
    exit /b
)

:: Testar Python da venv
if not exist "%PY%" (
    echo ❌ ERRO: Python da venv não encontrado:
    echo Caminho esperado:
    echo %PY%
    pause
    exit /b
)

:: Testar app.py
if not exist "%APP%" (
    echo ❌ ERRO: app.py não encontrado no caminho:
    echo %APP%
    pause
    exit /b
)

echo 🟢 Instalando serviço SGCServer...

"%NSSM%" install SGCServer "%PY%"
"%NSSM%" set SGCServer AppDirectory "%ROOT%"
"%NSSM%" set SGCServer AppParameters "-m waitress --listen=0.0.0.0:5050 app:app"
"%NSSM%" set SGCServer DisplayName "SGC - Servidor"
"%NSSM%" set SGCServer Start SERVICE_AUTO_START

echo 🟢 Serviço instalado com sucesso!
pause
