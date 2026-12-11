@echo off
rem CalcoCad - start on Windows 11 (double-click).
rem The first time it installs "uv" (the Python manager) and the dependencies; then it opens the browser.
setlocal
cd /d "%~dp0"

where uv >nul 2>nul
if errorlevel 1 (
  if exist "%USERPROFILE%\.local\bin\uv.exe" (
    set "PATH=%USERPROFILE%\.local\bin;%PATH%"
  ) else (
    echo Installing uv ^(only once^)...
    powershell -NoProfile -ExecutionPolicy ByPass -Command "irm https://astral.sh/uv/install.ps1 | iex"
    set "PATH=%USERPROFILE%\.local\bin;%PATH%"
  )
)

where uv >nul 2>nul
if errorlevel 1 (
  echo.
  echo Could not install uv. Install it by hand with:
  echo   winget install --id=astral-sh.uv -e
  echo and run this file again.
  pause
  exit /b 1
)

rem The Python environment lives outside the project folder: if the folder is in OneDrive or on a synced
rem Desktop, hundreds of MB of libraries are not synced.
set "UV_PROJECT_ENVIRONMENT=%LOCALAPPDATA%\CalcoCAD\venv"

echo Starting CalcoCad... ^(the first time takes a few minutes while Python and the libraries download^)
uv run --frozen calco %*
if errorlevel 1 pause
