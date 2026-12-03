@echo off
setlocal EnableDelayedExpansion
cd /d "%~dp0"
set PYTHONUTF8=1
title RaidBot

rem ---- running from inside the zip? Windows puts those files in a temp folder ----
set "HERE=%~dp0"
if /i not "!HERE:\AppData\Local\Temp\=!"=="!HERE!" (
  echo.
  echo  RaidBot is being opened from inside the zip file, so it can't save anything.
  echo.
  echo  1. Close this window.
  echo  2. Right-click RaidBot.zip and choose "Extract All...".
  echo  3. Open the extracted RaidBot folder and double-click start.bat.
  echo.
  pause
  exit /b 1
)

rem ---- find Python 3.10+, or install it ----
set "PY="
call :checkpy python
if not defined PY call :checkpy py
if not defined PY call :checkpy "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if not defined PY call :installpy
if not defined PY (
  echo.
  echo  Python couldn't be set up. Install it from https://www.python.org/downloads/
  echo  and tick "Add python.exe to PATH", then open start.bat again.
  pause
  exit /b 1
)
if not exist state mkdir state
> "state\python_path.txt" echo !PY!

rem ---- install the add-ons RaidBot uses, the first time only ----
"%PY%" -c "import cv2, mss, pyautogui, pynput, yaml, numpy" >nul 2>nul
if errorlevel 1 (
  echo.
  echo  Setting up RaidBot. This happens once and takes a minute or two...
  echo.
  "%PY%" -m pip install --disable-pip-version-check -r requirements.txt
  if errorlevel 1 (
    echo.
    echo  Setup failed. Check your internet connection and try again.
    pause
    exit /b 1
  )
  call :shortcut
)

rem ---- go: no arguments opens the window app, anything else is a command ----
if "%~1"=="" (
  call :pyw
  start "" "!PYW!" "%~dp0app.py"
  exit /b 0
)
"%PY%" main.py %*
if errorlevel 1 pause
exit /b 0


:pyw
rem pythonw runs the app without a console window
set "PYW=!PY:python.exe=pythonw.exe!"
if /i "!PY!"=="python" set "PYW=pythonw"
if /i "!PY!"=="py" set "PYW=pyw"
exit /b


:checkpy
"%~1" -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul && set "PY=%~1"
exit /b

:installpy
echo.
echo  RaidBot needs Python, which isn't on this PC yet.
echo  It can download and install it for you now: about 25 MB, from python.org, one time only.
echo.
choice /c YN /m " Install Python now"
if errorlevel 2 exit /b
echo  Downloading Python...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ProgressPreference='SilentlyContinue'; [Net.ServicePointManager]::SecurityProtocol='Tls12'; Invoke-WebRequest -UseBasicParsing 'https://www.python.org/ftp/python/3.12.8/python-3.12.8-amd64.exe' -OutFile (Join-Path $env:TEMP 'raidbot-python-setup.exe')"
if not exist "%TEMP%\raidbot-python-setup.exe" (
  echo  Download failed. Check your internet connection.
  exit /b
)
echo  Installing Python, please wait...
"%TEMP%\raidbot-python-setup.exe" /quiet InstallAllUsers=0 PrependPath=1 Include_test=0
del "%TEMP%\raidbot-python-setup.exe" >nul 2>nul
call :checkpy "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if defined PY echo  Python installed.
exit /b

:shortcut
for /f "usebackq delims=" %%d in (`powershell -NoProfile -Command "[Environment]::GetFolderPath('Desktop')"`) do set "DESK=%%d"
if not defined DESK exit /b
if exist "%DESK%\RaidBot.lnk" exit /b
echo.
choice /c YN /m " Put a RaidBot shortcut on your desktop"
if errorlevel 2 exit /b
powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut('%DESK%\RaidBot.lnk'); $s.TargetPath='%~dp0start.bat'; $s.WorkingDirectory='%~dp0'; $s.IconLocation='%SystemRoot%\System32\shell32.dll,137'; $s.WindowStyle=7; $s.Save()"
exit /b
