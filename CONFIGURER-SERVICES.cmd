@echo off
rem Enregistre dans .env les jetons BurstFlow (Vercel, Railway, Supabase) et la cle Google Maps. Double-clic suffit.
chcp 65001 >nul
cd /d "%~dp0"
".venv\Scripts\python.exe" -W ignore -m oris_local.configurer services
