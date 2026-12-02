@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo === Guncelleniyor ===
git pull || (echo HATA: git pull basarisiz. Git kurulu mu? & pause & exit /b 1)
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -m pip install -q -r requirements.txt
) else (
  call install.bat
)
echo.
echo Guncel! run.bat ile baslatabilirsin.
pause
