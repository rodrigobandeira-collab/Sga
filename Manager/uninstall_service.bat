@echo off
chcp 65001 >nul
title ❌ Remover Serviço SGCServer

echo ==============================================
echo      ❌ REMOÇÃO DO SERVIÇO SGCServer
echo ==============================================

set NSSM=C:\nssm\nssm.exe

:: Verificar NSSM
if not exist "%NSSM%" (
    echo ❌ ERRO: Não encontrei NSSM em C:\nssm
    pause
    exit /b
)

echo 🔍 Verificando se o serviço existe...
sc query SGCServer >nul 2>&1
if errorlevel 1 (
    echo ⚠️ O serviço SGCServer não existe.
    pause
    exit /b
)

echo 🛑 Parando serviço...
net stop SGCServer

echo 🗑️ Removendo serviço...
"%NSSM%" remove SGCServer confirm

echo ✅ Serviço removido com sucesso!
pause
