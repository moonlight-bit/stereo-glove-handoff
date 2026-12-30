@echo off
where pythonw >nul 2>nul
if %errorlevel%==0 (
    start "" pythonw "%~dp0simulation\thunder_fighter\launcher.py"
) else (
    start "" python "%~dp0simulation\thunder_fighter\launcher.py"
)
