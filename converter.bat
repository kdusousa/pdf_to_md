@echo off
chcp 65001 >nul
title PDF para Markdown
if not exist "%~dp0.venv\Scripts\python.exe" goto sem_venv
"%~dp0.venv\Scripts\python.exe" -B "%~dp0converter.py" %*
goto fim

:sem_venv
echo Ambiente .venv nao encontrado. Siga a secao "Instalacao" do README.md.

:fim
echo.
pause
