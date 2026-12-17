@echo off
rem Runs the TokenOps CLI on Windows. Codex's sandbox cannot start the Microsoft Store "python"
rem alias (WindowsApps), so this finds a real python.exe: on PATH outside WindowsApps, then the
rem usual install folders. Usage: tokenops.cmd doctor 7
setlocal EnableDelayedExpansion
set "CLI=%~dp0..\scripts\tokenops_cli.py"
for /f "delims=" %%P in ('where python python3 2^>nul') do (
  echo %%P| findstr /i /c:"\WindowsApps\" >nul || (
    "%%P" "%CLI%" %*
    exit /b !errorlevel!
  )
)
for /d %%D in ("%LOCALAPPDATA%\Python\pythoncore-3*" "%LOCALAPPDATA%\Programs\Python\Python3*" "%ProgramFiles%\Python3*") do (
  if exist "%%~D\python.exe" (
    "%%~D\python.exe" "%CLI%" %*
    exit /b !errorlevel!
  )
)
echo TokenOps needs Python 3.9 or newer: https://www.python.org/downloads/ 1>&2
exit /b 9009
