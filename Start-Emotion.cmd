@echo off
setlocal
pushd "%~dp0"
if exist "runtime\EmotionGame.exe" (
    "runtime\EmotionGame.exe" %*
) else if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -B -X utf8 game_server.py %*
) else (
    python -B -X utf8 game_server.py %*
)
set "result=%errorlevel%"
popd
if not "%result%"=="0" pause
exit /b %result%
