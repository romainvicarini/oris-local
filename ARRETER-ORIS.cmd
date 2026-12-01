@echo off
rem Arrete le serveur ORIS local (Ollama reste disponible pour d'autres usages).
powershell -NoProfile -Command "$p = Get-CimInstance Win32_Process -Filter \"Name like 'python%%'\" | ? { $_.CommandLine -match '-m oris_local' }; if ($p) { $p | %% { Stop-Process -Id $_.ProcessId -Force }; 'ORIS arrete.' } else { 'ORIS ne tournait pas.' }"
powershell -NoProfile -Command "Start-Sleep 2"
