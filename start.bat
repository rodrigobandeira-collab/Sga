@echo off
echo ========================================
echo Iniciando Aplicacao Flask
echo ========================================
echo.

REM Usa venv local (evita problemas com rede) ou venv no projeto
set "VENV_WAITRESS="
if exist "%LOCALAPPDATA%\Cirurgia-venv\Scripts\waitress-serve.exe" (
    echo Usando ambiente virtual local...
    set "VENV_WAITRESS=%LOCALAPPDATA%\Cirurgia-venv\Scripts\waitress-serve.exe"
) else if exist venv\Scripts\waitress-serve.exe (
    echo Usando ambiente virtual do projeto...
    set "VENV_WAITRESS=%~dp0venv\Scripts\waitress-serve.exe"
)

if "%VENV_WAITRESS%"=="" (
    echo ERRO: Waitress nao encontrado. Instale com: pip install waitress
    pause
    exit /b 1
)

REM Executa com run:app (NAO use app:app - o modulo app nao exporta a variavel app)
echo Iniciando aplicacao (Waitress porta 5050)...
"%VENV_WAITRESS%" --threads=16 --port=5050 run:app

REM Mantem o terminal aberto apos execucao
pause
