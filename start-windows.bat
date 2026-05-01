@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion

set "APP_NAME=java-ai-langchain4j"
set "APP_PORT=8080"
set "PYTHON_VERSION=3.13"

if exist .env (
    for /f "usebackq tokens=1,* delims==" %%A in (`findstr /R /C:"^APP_NAME=" /C:"^SPRING_APPLICATION_NAME=" /C:"^PORT=" /C:"^SERVER_PORT=" .env`) do (
        if /I "%%A"=="APP_NAME" set "APP_NAME=%%B"
        if /I "%%A"=="SPRING_APPLICATION_NAME" set "APP_NAME=%%B"
        if /I "%%A"=="PORT" set "APP_PORT=%%B"
        if /I "%%A"=="SERVER_PORT" set "APP_PORT=%%B"
    )
)

echo ====================================
echo Starting %APP_NAME%
echo ====================================
echo.

echo [1/7] Checking package manager...
where uv >nul 2>&1
if errorlevel 1 (
    echo [Info] uv not found, falling back to pip
    set "USE_UV=0"
) else (
    echo [OK] uv detected
    set "USE_UV=1"
)
echo.

echo [2/7] Checking Python version file...
if exist .python-version (
    set /p PYTHON_VERSION=<.python-version
    echo [Info] Current .python-version: !PYTHON_VERSION!
    echo !PYTHON_VERSION! | findstr /C:"3.10" >nul
    if not errorlevel 1 (
        echo [Warn] Python 3.10 is not supported, switching to 3.13
        echo 3.13> .python-version
        set "PYTHON_VERSION=3.13"
    )
) else (
    echo [Info] Creating .python-version
    echo 3.13> .python-version
)
echo.

echo [3/7] Creating or syncing virtual environment...
if exist .venv\Scripts\python.exe (
    echo [Info] Existing virtual environment detected
    if "%USE_UV%"=="1" (
        uv sync 2>nul
        if errorlevel 1 (
            echo [Warn] uv sync failed, using pip install -e .
            .venv\Scripts\python.exe -m pip install -e . -q
        ) else (
            echo [OK] uv sync completed
        )
    ) else (
        .venv\Scripts\python.exe -m pip install -e . -q
    )
) else (
    echo [Info] Creating a new virtual environment
    if "%USE_UV%"=="1" (
        uv sync 2>nul
        if not errorlevel 1 (
            echo [OK] uv sync completed
            goto :venv_ready
        )
        echo [Warn] uv sync failed, using python -m venv
    )

    python -m venv .venv
    if errorlevel 1 (
        echo [Error] Failed to create virtual environment
        echo [Tip] Please make sure Python 3.11+ is installed
        pause
        exit /b 1
    )

    .venv\Scripts\python.exe -m pip install --upgrade pip -q
    .venv\Scripts\python.exe -m pip install -e . -q
    if errorlevel 1 (
        echo [Error] Failed to install dependencies
        pause
        exit /b 1
    )
)

:venv_ready
echo [OK] Virtual environment is ready
echo.

set "PYTHON_CMD=.venv\Scripts\python.exe"

echo [4/7] Starting Milvus...
docker ps --format "{{.Names}}" | findstr "milvus-standalone" >nul 2>&1
if not errorlevel 1 (
    echo [Info] Milvus is already running
) else (
    docker compose -f vector-database.yml up -d
    if errorlevel 1 (
        echo [Error] Failed to start Docker services. Please make sure Docker Desktop is running.
        pause
        exit /b 1
    )
    echo [Info] Waiting for Milvus to start...
    timeout /t 10 /nobreak >nul
)
echo [OK] Milvus is ready
echo.

echo [5/7] Starting CLS MCP server...
start "CLS MCP Server" /min %PYTHON_CMD% mcp_servers/cls_server.py
timeout /t 2 /nobreak >nul
echo [OK] CLS MCP server started
echo.

echo [6/7] Starting Monitor MCP server...
start "Monitor MCP Server" /min %PYTHON_CMD% mcp_servers/monitor_server.py
timeout /t 2 /nobreak >nul
echo [OK] Monitor MCP server started
echo.

echo [7/7] Starting FastAPI service on port %APP_PORT%...
start "SuperBizAgent API" %PYTHON_CMD% -m uvicorn app.main:app --host 0.0.0.0 --port %APP_PORT%
echo [Info] Waiting for API startup...
timeout /t 15 /nobreak >nul
echo.

echo [Info] Checking API health...
curl -s http://localhost:%APP_PORT%/health >nul 2>&1
if errorlevel 1 (
    echo [Warn] API may still be starting, please wait a little longer
) else (
    echo [OK] FastAPI service is healthy
    echo.
    echo [Info] Uploading knowledge files...
    for %%f in (aiops-docs\*.md) do (
        echo   Uploading: %%~nxf
        curl -s -X POST http://localhost:%APP_PORT%/api/upload -F "file=@%%f" >nul 2>&1
    )
    echo [OK] Knowledge upload completed
)

echo.
echo ====================================
echo Startup Complete
echo ====================================
echo App Name: %APP_NAME%
echo Web UI: http://localhost:%APP_PORT%
echo API Docs: http://localhost:%APP_PORT%/docs
echo Logs:
echo   - FastAPI: logs\app_*.log
echo   - CLS MCP: mcp_cls.log
echo   - Monitor MCP: mcp_monitor.log
echo Stop services with: stop-windows.bat
echo ====================================
pause
