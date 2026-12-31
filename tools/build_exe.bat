@echo off
rem Rebuilds "Card Studio\Card Studio.exe" from app\ and engine\. Needs Python with PyInstaller, Pillow and numpy.
cd /d "%~dp0\.."
python -m PyInstaller --noconfirm --clean --windowed --name "Card Studio" ^
  --distpath "." --workpath "%TEMP%\cardstudio_build" --specpath "%TEMP%\cardstudio_build" ^
  --paths "app" --paths "engine" --paths "tools\holo" --hidden-import claws_engine --hidden-import claws_video --hidden-import holo_render --hidden-import video_window --hidden-import selftest ^
  --icon "%CD%\app\card_studio.ico" "app\card_studio.py"
