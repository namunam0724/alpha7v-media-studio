@echo off
setlocal
cd /d "%~dp0"
title Alpha7V Media Studio - Windows Build
echo ========================================================
echo   Alpha7V Media Studio - Windows .exe Build Script
echo ========================================================
echo.

set PYTHON_CMD=
py -3 --version >nul 2>&1
if %errorlevel%==0 set PYTHON_CMD=py -3
if not defined PYTHON_CMD (
    python --version >nul 2>&1
    if %errorlevel%==0 set PYTHON_CMD=python
)
if not defined PYTHON_CMD (
    echo [ERROR] Python 3 not found.
    echo Install Python 3.11+ from https://www.python.org/downloads/windows/
    echo (Check 'Add python.exe to PATH' during install)
    echo Or use GitHub Actions: .github\workflows\build-windows.yml
    pause
    exit /b 1
)

echo Using Python:
%PYTHON_CMD% --version
echo.

echo [1/4] Creating virtual environment (.venv_build)...
%PYTHON_CMD% -m venv .venv_build
if %errorlevel% neq 0 goto :error

echo [2/4] Installing PySide6, Pillow, OpenCV, PyInstaller (may take 1-3 min)...
call ".venv_build\Scripts\activate.bat"
if %errorlevel% neq 0 goto :error
python -m pip install --upgrade pip
pip install PySide6 Pillow opencv-python-headless pyinstaller
if %errorlevel% neq 0 goto :error

echo [3/4] Building standalone EXE (may take 1-2 min)...
pyinstaller --noconfirm --clean alpha7v_media_studio.spec
if %errorlevel% neq 0 goto :error

echo [4/4] Copying EXE...
if exist "dist\alpha7v-media-studio.exe" (
    copy /y "dist\alpha7v-media-studio.exe" "alpha7v-media-studio.exe" >nul
    echo.
    echo [DONE] Created: %~dp0alpha7v-media-studio.exe
    echo You can copy this single .exe file to any Windows PC without Python.
) else (
    goto :error
)
echo.
pause
exit /b 0

:error
echo.
echo [ERROR] Build failed. Check the messages above.
pause
exit /b 1
