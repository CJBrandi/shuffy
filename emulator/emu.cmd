@echo off
rem The emulator from this repository. The first time it gets itself what it needs.
setlocal
set "venv=%USERPROFILE%\.shuffy-emulator\venv"
if not exist "%venv%\ready" (
    echo First start: getting the display driver and the window library, about 30 MB 1>&2
    py -3 -m venv "%venv%" || exit /b 1
    "%venv%\Scripts\python.exe" -m pip install -q --disable-pip-version-check -r "%~dp0requirements.txt" || exit /b 1
    type nul > "%venv%\ready"
)
set "PYTHONPATH=%~dp0."
"%venv%\Scripts\python.exe" -P -m shuffy_emulator %*
exit /b %errorlevel%
