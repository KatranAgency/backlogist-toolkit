@echo off
chcp 65001 >nul 2>&1
echo.
echo ============================================================
echo   Quality Gate
echo ============================================================
echo.

:: Optional first argument: project root. Default: parent of the kit directory.
set KIT=%~dp0..
if "%~1"=="" (
    set ROOT=%~dp0..\..
) else (
    set ROOT=%~1
)

echo [1/2] build-lint...
python "%KIT%\build-lint.py" --project "%ROOT%"
echo.

echo [2/2] doc-health...
python "%KIT%\doc-health.py" --project "%ROOT%"
echo.

echo ============================================================
echo   Done. Press any key to close.
echo ============================================================
pause >nul
