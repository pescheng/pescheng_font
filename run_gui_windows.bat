@echo off
REM KurdiFont - double-click to open the window (needs Python 3.8+ from python.org)
python -m pip install --quiet -r "%~dp0requirements.txt"
python "%~dp0kurdifont_gui.py"
pause
