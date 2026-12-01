@echo off
rem Connecte l'agenda Google et Notion a ORIS local (secrets saisis ici, stockes dans .env).
chcp 65001 >nul
cd /d "%~dp0"
".venv\Scripts\python.exe" -W ignore -m oris_local.configurer
