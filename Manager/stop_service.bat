@echo off
title Parar Serviço SGC
color 0C

echo 🛑 Parando SGCServer...
nssm stop SGCServer

echo ✔ Serviço parado!
pause
