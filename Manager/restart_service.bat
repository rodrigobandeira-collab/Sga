@echo off
title Reiniciar Serviço SGC
color 0E

echo 🔄 Reiniciando SGCServer...
nssm stop SGCServer
nssm start SGCServer

echo ✔ Serviço reiniciado!
pause
