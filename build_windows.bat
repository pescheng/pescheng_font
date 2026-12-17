@echo off
REM Builds KurdiFont.exe (window) and kurdifont-cli.exe in the "dist" folder.
REM Needs Python 3.10+ from python.org (tick "Add python to PATH").
python -m pip install --upgrade pip
python -m pip install -r requirements.txt pyinstaller
python -m PyInstaller --noconfirm --onefile --windowed --name PeschengFont ^
  --collect-all fontTools --collect-all uharfbuzz --collect-all pathops ^
  --collect-all ttfautohint --exclude-module pkg_resources --add-data kurdifont/ui.html:kurdifont kurdifont_gui.py
python -m PyInstaller --noconfirm --onefile --console --name pescheng-cli ^
  --collect-all fontTools --collect-all uharfbuzz --collect-all pathops ^
  --collect-all ttfautohint --exclude-module pkg_resources kurdifont_cli.py
echo.
echo Done: dist\PeschengFont.exe  and  dist\pescheng-cli.exe
pause
