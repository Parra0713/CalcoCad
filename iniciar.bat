@echo off
rem Calco a CAD - arranque en Windows 11 (doble clic).
rem La primera vez instala "uv" (gestor de Python) y las dependencias; luego abre el navegador.
setlocal
cd /d "%~dp0"

where uv >nul 2>nul
if errorlevel 1 (
  if exist "%USERPROFILE%\.local\bin\uv.exe" (
    set "PATH=%USERPROFILE%\.local\bin;%PATH%"
  ) else (
    echo Instalando uv ^(una sola vez^)...
    powershell -NoProfile -ExecutionPolicy ByPass -Command "irm https://astral.sh/uv/install.ps1 | iex"
    set "PATH=%USERPROFILE%\.local\bin;%PATH%"
  )
)

where uv >nul 2>nul
if errorlevel 1 (
  echo.
  echo No se pudo instalar uv. Instalalo a mano con:
  echo   winget install --id=astral-sh.uv -e
  echo y vuelve a ejecutar este archivo.
  pause
  exit /b 1
)

rem El entorno de Python va fuera de la carpeta del proyecto: si la carpeta esta en OneDrive o en el
rem Escritorio sincronizado, asi no se sincronizan cientos de MB de librerias.
set "UV_PROJECT_ENVIRONMENT=%LOCALAPPDATA%\CalcoCAD\venv"

echo Iniciando Calco a CAD... ^(la primera vez tarda unos minutos mientras descarga Python y librerias^)
uv run --frozen calco %*
if errorlevel 1 pause
