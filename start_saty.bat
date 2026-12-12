@echo off
setlocal
cd /d "%~dp0"

echo ==================================================
echo   SATY - Personal AI Desktop Assistant Launcher
echo ==================================================

if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] Python virtual environment not found at .venv\Scripts\python.exe
    echo Run setup instructions in README.md first.
    pause
    exit /b 1
)

if not exist ".env" (
    echo [INFO] .env file not found. Creating from .env.example...
    copy ".env.example" ".env" >nul
)

echo [1/2] Starting SATY FastAPI Backend on http://127.0.0.1:8000 ...
start "SATY Backend" cmd /k ""%~dp0.venv\Scripts\python.exe" -m uvicorn backend.main:app --host 127.0.0.1 --port 8000"

timeout /t 2 /nobreak >nul

echo [2/2] Starting SATY Futuristic HUD Frontend on http://localhost:5173 ...
start "SATY Frontend" cmd /k "cd /d "%~dp0frontend" && npm.cmd run dev"

timeout /t 3 /nobreak >nul
start "" "http://localhost:5173"

echo SATY is launching! Close the terminal windows to stop SATY.
endlocal
