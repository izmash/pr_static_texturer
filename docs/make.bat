@echo off
rem Build the documentation: make html
cd /d "%~dp0"
if "%1" == "clean" (
    rmdir /s /q _build generated
    exit /b
)
python -m sphinx -W --keep-going -b html . _build/html
