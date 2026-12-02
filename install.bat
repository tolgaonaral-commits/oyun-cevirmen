@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo === Oyun Cevirmen kurulumu ===
set "PY="
py -3.12 --version >nul 2>nul && set "PY=py -3.12"
if not defined PY (py -3 --version >nul 2>nul && set "PY=py -3")
if not defined PY (python --version >nul 2>nul && set "PY=python")
if not defined PY (python3 --version >nul 2>nul && set "PY=python3")
if not defined PY (
  echo Python bulunamadi!
  echo https://www.python.org/downloads/ adresinden kur ve "Add python.exe to PATH" kutusunu isaretle.
  pause & exit /b 1
)
echo Kullanilan Python: %PY%
%PY% --version
%PY% -c "import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)" || (echo Python 3.10 veya daha yenisi gerekli! & pause & exit /b 1)

set "VPY=%~dp0.venv\Scripts\python.exe"
if not exist "%VPY%" (
  if exist .venv (echo Bozuk .venv klasoru siliniyor... & rmdir /s /q .venv)
  echo Sanal ortam olusturuluyor...
  %PY% -m venv .venv
)
if not exist "%VPY%" (echo HATA: .venv olusturulamadi. & pause & exit /b 1)

"%VPY%" -m pip install --upgrade pip
"%VPY%" -m pip install -r requirements.txt
if errorlevel 1 goto :diagnose

echo.
echo --- Istege bagli: RapidOCR (yedek OCR motoru) ---
"%VPY%" -m pip install rapidocr_onnxruntime >nul 2>nul && goto :done
"%VPY%" -m pip install rapidocr onnxruntime >nul 2>nul && goto :done
echo (RapidOCR kurulamadi - sorun degil, Windows OCR kullanilacak.)
goto :done

:diagnose
echo.
echo ===== Hangi paket sorunlu? Tek tek deneniyor... =====
for /f "usebackq eol=# tokens=1 delims=;" %%P in ("requirements.txt") do (
  "%VPY%" -m pip install "%%P" >nul 2>nul && (echo   OK    %%P) || (echo   HATA  %%P)
)
echo.
echo HATA: Paket kurulumu basarisiz. Bu listeyi (HATA yazanlari) bana gonder.
pause & exit /b 1

:done
echo.
echo Kurulum tamam! Simdi run.bat ile baslatabilir veya build_exe.bat ile exe yapabilirsin.
pause
