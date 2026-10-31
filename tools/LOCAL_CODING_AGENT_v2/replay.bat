@echo off
setlocal
cd /d "%~dp0"
set "PYEXE="
if exist "python_path.dat" set /p PYEXE=<"python_path.dat"
if defined PYEXE goto run
if exist "%~dp0python\python.exe" set "PYEXE=%~dp0python\python.exe"
if defined PYEXE goto run
if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set "PYEXE=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if defined PYEXE goto run
if exist "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" set "PYEXE=%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
if defined PYEXE goto run
for /f "delims=" %%i in ('py -3.12 -c "import sys;print(sys.executable)" 2^>nul') do set "PYEXE=%%i"
if defined PYEXE goto run
for /f "delims=" %%i in ('py -3.13 -c "import sys;print(sys.executable)" 2^>nul') do set "PYEXE=%%i"
if defined PYEXE goto run
echo [AGENT] Python 3.12 or later was not found.
echo       Put Python in the "python" folder, or write the full path of python.exe
echo       (no quotes) into python_path.dat in this folder.
pause
exit /b 1
:run
"%PYEXE%" -I -B -X utf8 "%~dp0app\agent.py" --replay
echo.
pause
