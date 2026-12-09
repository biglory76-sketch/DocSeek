@echo off
cd /d "%~dp0"
set "PYEXE="
for /f "delims=" %%P in ('py -3 -c "import sqlite3,tkinter,sys;print(sys.executable)" 2^>nul') do set "PYEXE=%%P"
if defined PYEXE if not exist "%PYEXE%" set "PYEXE="
if not defined PYEXE for /f "delims=" %%P in ('python -c "import sqlite3,tkinter,sys;print(sys.executable)" 2^>nul') do set "PYEXE=%%P"
if defined PYEXE if not exist "%PYEXE%" set "PYEXE="
if not defined PYEXE for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do if exist "%%D\python.exe" set "PYEXE=%%D\python.exe"
if not defined PYEXE for /d %%D in ("%ProgramFiles%\Python3*") do if exist "%%D\python.exe" set "PYEXE=%%D\python.exe"
if not defined PYEXE for /d %%D in ("C:\Python3*") do if exist "%%D\python.exe" set "PYEXE=%%D\python.exe"
if not defined PYEXE (
  echo [ERROR] Python not found. Install Python 3.10+ from https://www.python.org/downloads/
  pause
  exit /b 1
)
echo Using %PYEXE%
echo [1/2] Installing PyInstaller...
"%PYEXE%" -m pip install --upgrade pyinstaller pypdfium2
echo [2/2] Building exe...
"%PYEXE%" "%~dp0make_version.py"
"%PYEXE%" -m PyInstaller --noconfirm --clean --onedir --windowed --name DocSeek --icon assets\docseek.ico --version-file version_info.txt --add-data "assets;assets" --collect-all pypdfium2 --collect-all pypdfium2_raw --exclude-module numpy --exclude-module PIL --exclude-module charset_normalizer app.py
echo.
echo Done: dist\DocSeek\DocSeek.exe
pause
