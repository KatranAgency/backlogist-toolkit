@echo off
chcp 65001 >nul 2>&1
echo Installing git pre-commit hook...

set HOOK_SRC=%~dp0pre-commit

for /f "delims=" %%i in ('git -C "%~dp0." rev-parse --absolute-git-dir 2^>nul') do set GITDIR=%%i
if not defined GITDIR (
    echo FAIL: not inside a git repository.
    pause
    exit /b 1
)

copy /Y "%HOOK_SRC%" "%GITDIR%\hooks\pre-commit" >nul 2>&1
if %ERRORLEVEL% EQU 0 (
    echo OK: pre-commit hook installed into %GITDIR%\hooks
) else (
    echo FAIL: could not copy hook. Check that %GITDIR%\hooks exists.
)
pause
