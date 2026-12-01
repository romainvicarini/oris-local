@echo off
rem Connecte Google Agenda et Gmail a ORIS (consentement dans le navigateur). Double-clic suffit.
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
pushd "%~dp0"
".venv\Scripts\python.exe" -m oris_local.connecter_google
popd
