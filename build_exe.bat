@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "VPY=%~dp0.venv\Scripts\python.exe"
if not exist "%VPY%" (echo Kurulum eksik! Once install.bat calistir. & pause & exit /b 1)
"%VPY%" -m pip install pyinstaller
if errorlevel 1 (echo HATA: PyInstaller kurulamadi. & pause & exit /b 1)
"%VPY%" -m PyInstaller --noconfirm --clean --windowed --name OyunCevirmen ^
  --collect-data wordfreq ^
  --collect-submodules winrt ^
  --hidden-import winrt.windows.foundation.collections ^
  --hidden-import PySide6.QtTextToSpeech ^
  --icon assets\icon.ico --add-data "assets;assets" ^
  run.py
if not exist "dist\OyunCevirmen\OyunCevirmen.exe" (
  echo. & echo HATA: exe olusturulamadi. Yukaridaki hata yazisini gonder.
  pause & exit /b 1
)
echo.
echo Bitti! Uygulaman: %~dp0dist\OyunCevirmen\OyunCevirmen.exe
explorer "%~dp0dist\OyunCevirmen"
pause
