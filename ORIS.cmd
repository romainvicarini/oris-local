@echo off
rem Lance ORIS local (si besoin) puis ouvre sa fenetre. Double-clic suffit.
setlocal
set ROOT=%~dp0
set PORT=8790

rem 1) IA locale (Ollama) : demarre le service s'il ne repond pas.
powershell -NoProfile -Command "try { Invoke-WebRequest http://127.0.0.1:11434 -UseBasicParsing -TimeoutSec 2 | Out-Null; exit 0 } catch { exit 1 }"
if errorlevel 1 start "" /min "%LOCALAPPDATA%\Programs\Ollama\ollama.exe" serve

rem 2) Serveur ORIS en arriere-plan, sans console (journal : data\logs\oris.log).
powershell -NoProfile -Command "try { Invoke-WebRequest http://127.0.0.1:%PORT%/ -UseBasicParsing -TimeoutSec 2 | Out-Null; exit 0 } catch { exit 1 }"
if errorlevel 1 (
  pushd "%ROOT%"
  start "" "%ROOT%.venv\Scripts\pythonw.exe" -m oris_local
  popd
)

rem 3) Attend que le serveur reponde (60 s max), puis ouvre la fenetre avec le jeton.
powershell -NoProfile -Command "$t=0; while ($t -lt 60) { try { Invoke-WebRequest http://127.0.0.1:%PORT%/ -UseBasicParsing -TimeoutSec 2 | Out-Null; exit 0 } catch { Start-Sleep 1; $t++ } }; exit 1"
if errorlevel 1 ( echo ORIS ne demarre pas : voir %ROOT%data\logs\oris.log & pause & exit /b 1 )
rem findstr sans /b : tolere un BOM UTF-8 en tete de .env (sinon le jeton sort vide).
for /f "usebackq tokens=1,* delims==" %%A in (`findstr /c:"ORIS_LOCAL_TOKEN=" "%ROOT%.env"`) do set TOKEN=%%B

set URL=http://127.0.0.1:%PORT%/?t=%TOKEN%
set CHROME=%ProgramFiles%\Google\Chrome\Application\chrome.exe
if not exist "%CHROME%" set CHROME=%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe
if not exist "%CHROME%" set CHROME=%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe
if exist "%CHROME%" ( start "" "%CHROME%" --app=%URL% --user-data-dir="%LOCALAPPDATA%\ORIS\profil-local" --window-size=1440,900 --start-maximized ) else ( start "" "%URL%" )
endlocal
