@echo off
chcp 65001 >nul 2>&1
echo.
echo ============================================================
echo   Quality Kit - Setup
echo ============================================================
echo.

:: Optional first argument: project root. Default: parent of the kit directory.
set KIT=%~dp0..
if "%~1"=="" (
    set ROOT=%~dp0..\..
) else (
    set ROOT=%~1
)

:: Step 1: Python
echo [1/5] Checking Python...
python --version >nul 2>&1
if %ERRORLEVEL% NEQ 0 (
    echo   FAIL: Python not found in PATH. Install Python 3.10+ and retry.
    goto :fail
)
python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
if %ERRORLEVEL% NEQ 0 (
    echo   FAIL: Python 3.10 or newer is required.
    goto :fail
)
for /f "tokens=2 delims= " %%v in ('python --version 2^>^&1') do echo   OK: Python %%v

:: Step 2: Git
echo [2/5] Checking git...
git -C "%ROOT%" rev-parse --git-dir >nul 2>&1
if %ERRORLEVEL% NEQ 0 (
    echo   SKIP: Not a git repo. Pre-commit hook not installed.
    goto :skip_hook
)
echo   OK: git repo found

:: Step 3: Pre-commit hook
echo [3/5] Installing pre-commit hook...
copy /Y "%~dp0pre-commit" "%ROOT%\.git\hooks\pre-commit" >nul 2>&1
if %ERRORLEVEL% EQU 0 (
    echo   OK: .git/hooks/pre-commit installed
) else (
    echo   WARN: Could not copy hook
)
goto :after_hook

:skip_hook
echo [3/5] Skipped (no git repo)

:after_hook

:: Step 4: doc-meta scaffold (copied from templates, never overwritten)
echo [4/5] Checking doc-meta scaffold...
if exist "%ROOT%\doc-meta\doc-registry.md" (
    echo   OK: doc-meta already exists
) else (
    echo   Creating doc-meta from templates...
    xcopy /E /I /Y "%KIT%\templates\doc-meta" "%ROOT%\doc-meta" >nul
    if errorlevel 1 (
        echo   WARN: Could not copy templates\doc-meta
    ) else (
        echo   OK: doc-meta created
    )
)

:: Step 5: First run
echo [5/5] Running baseline checks...
echo.
python "%KIT%\build-lint.py" --project "%ROOT%"
echo.
python "%KIT%\doc-health.py" --project "%ROOT%"
echo.

echo ============================================================
echo   Setup complete.
echo.
echo   Manual run:    run-checks.bat
echo   Single check:  python quality-kit\build-lint.py --check mojibake
echo   Auto-fix:      python quality-kit\build-lint.py --fix
echo   Help:          python quality-kit\build-lint.py --help
echo ============================================================
pause
goto :eof

:fail
echo.
echo Setup failed. Fix the issue above and retry.
pause
exit /b 1
