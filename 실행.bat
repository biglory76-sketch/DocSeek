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
"%PYEXE%" -c "import pypdfium2" >nul 2>nul
if errorlevel 1 (
  echo Installing PDF module - first run only...
  "%PYEXE%" -m pip install --user --disable-pip-version-check pypdfium2
)
for %%F in ("%PYEXE%") do set "PYW=%%~dpFpythonw.exe"
if not exist "%PYW%" set "PYW=%PYEXE%"
start "" "%PYW%" "%~dp0app.py"
exit /b 0
