@echo off
rem Declencheur d'ouverture ORIS : lancer, statut, pause, reprendre, arreter, rattraper, journal, installer.
cd /d "%~dp0"
".venv\Scripts\python.exe" -m oris_local.declencheur %*
