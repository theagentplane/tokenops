@echo off
rem Runs TokenOps on Windows: finds a real python.exe (on PATH outside the Microsoft Store alias
rem folder, then the usual install folders). "tokenops.cmd doctor 7" runs the CLI;
rem "tokenops.cmd hook <event>" runs a hook, which always exits 0 so it can never block a tool.
setlocal EnableDelayedExpansion
set "SCRIPT=%~dp0..\scripts\tokenops_cli.py"
set "HOOK="
if /i "%~1"=="hook" (
  set "SCRIPT=%~dp0..\scripts\tokenops_hook.py"
  set "HOOK=1"
  shift
)
set "ARGS="
:args
if "%~1"=="" goto run
set "ARGS=!ARGS! "%~1""
shift
goto args
:run
for /f "delims=" %%P in ('where python python3 2^>nul') do (
  echo %%P| findstr /i /c:"\WindowsApps\" >nul || (
    "%%P" "%SCRIPT%" !ARGS!
    if defined HOOK exit /b 0
    exit /b !errorlevel!
  )
)
for /d %%D in ("%LOCALAPPDATA%\Python\pythoncore-3*" "%LOCALAPPDATA%\Programs\Python\Python3*" "%ProgramFiles%\Python3*") do (
  if exist "%%~D\python.exe" (
    "%%~D\python.exe" "%SCRIPT%" !ARGS!
    if defined HOOK exit /b 0
    exit /b !errorlevel!
  )
)
where py >nul 2>nul && (
  py -3 "%SCRIPT%" !ARGS!
  if defined HOOK exit /b 0
  exit /b !errorlevel!
)
if defined HOOK exit /b 0
echo TokenOps needs Python 3.9 or newer: https://www.python.org/downloads/ 1>&2
exit /b 9009
