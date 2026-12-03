@echo off
rem Claws Card Studio launcher. Runs the packaged app if it is here, otherwise Python.
cd /d "%~dp0"
if exist "Card Studio\Card Studio.exe" (
  start "" "Card Studio\Card Studio.exe"
  goto :eof
)
if exist "python\pythonw.exe" (
  start "" "python\pythonw.exe" "app\card_studio.py"
  goto :eof
)
where pythonw >nul 2>nul
if %errorlevel%==0 (
  start "" pythonw "app\card_studio.py"
  goto :eof
)
echo Card Studio could not find its program files.
echo The "Card Studio" folder next to this file is missing, and Python is not installed.
echo Copy the whole CardStudio folder again, then try this file once more.
pause
