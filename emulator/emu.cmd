@echo off
rem The emulator from this repository. The first time it gets itself what it needs.
setlocal
set "venv=%USERPROFILE%\.shuffy-emulator\venv"
rem help needs nothing but Python, and must not install anything
if "%~1"=="help" goto help
if "%~1"=="--help" goto help
if "%~1"=="-h" goto help
rem fc compares: it is new, or it needs other packages now
fc /b "%~dp0requirements.txt" "%venv%\ready" >nul 2>&1
if errorlevel 1 (
    echo Getting the display driver, the window library and two small ones, about 30 MB 1>&2
    py -3 -m venv "%venv%" || exit /b 1
    "%venv%\Scripts\python.exe" -m pip install -q --disable-pip-version-check -r "%~dp0requirements.txt" || exit /b 1
    copy /y "%~dp0requirements.txt" "%venv%\ready" >nul
)
set "PYTHONPATH=%~dp0."
"%venv%\Scripts\python.exe" -P -m shuffy_emulator %*
exit /b %errorlevel%

:help
set "PYTHONPATH=%~dp0."
set PYTHONDONTWRITEBYTECODE=1
py -3 -P -m shuffy_emulator help
exit /b %errorlevel%
