@echo off
setlocal
cd /d "%~dp0"

set "VENV_PY=venv\Scripts\python.exe"
set "VENV_PYW=venv\Scripts\pythonw.exe"

rem --- Create the virtual environment on first run -------------------------
if not exist "%VENV_PY%" (
    where python >nul 2>nul
    if errorlevel 1 (
        echo Python 3 was not found on PATH.
        echo Install Python 3.10+ from python.org and try again.
        pause
        exit /b 1
    )
    echo Creating virtual environment...
    python -m venv venv
    if errorlevel 1 (
        echo Failed to create the virtual environment.
        pause
        exit /b 1
    )
)

rem --- Install dependencies if missing -------------------------------------
if exist "%VENV_PYW%" (
    "%VENV_PY%" -c "import PySide6" >nul 2>nul
    if errorlevel 1 (
        echo Installing dependencies...
        "%VENV_PY%" -m pip install -r requirements.txt
        if errorlevel 1 (
            echo Failed to install dependencies.
            pause
            exit /b 1
        )
    )
)

rem --- Launch silently in the background -----------------------------------
start "" "%VENV_PYW%" "main.py"
endlocal
