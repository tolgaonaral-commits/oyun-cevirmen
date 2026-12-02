@echo off
:: Windows'a Ingilizce OCR paketini kurar (Turkce Windows'ta gerekebilir). Yonetici olarak calisir.
net session >nul 2>&1 || (powershell -Command "Start-Process '%~f0' -Verb RunAs" & exit /b)
powershell -NoProfile -Command "Get-WindowsCapability -Online | Where-Object { $_.Name -Like 'Language.OCR*en-US*' } | Add-WindowsCapability -Online"
echo Tamam. Uygulamayi yeniden baslat.
pause
