@echo off
REM ============================================================
REM  Gera o PoE2AutoFlask.exe (nao precisa de Python para rodar)
REM  Coloque este .bat na mesma pasta do poe2_autoflask_gui.py
REM ============================================================
cd /d "%~dp0"

echo Procurando o Python...
set "PY="
for %%P in (py python python3 python3.13 python3.12 python3.11) do (
  if not defined PY (
    %%P -c "import sys" >nul 2>&1 && set "PY=%%P"
  )
)
if not defined PY if exist "%LOCALAPPDATA%\Microsoft\WindowsApps\python3.12.exe" set "PY=%LOCALAPPDATA%\Microsoft\WindowsApps\python3.12.exe"
if not defined PY (
  echo.
  echo Python nao encontrado.
  echo Instale pelo site https://www.python.org/downloads/
  echo e marque a opcao "Add python.exe to PATH" na instalacao.
  goto erro
)
echo Usando: %PY%
"%PY%" --version

echo [1/3] Instalando dependencias...
"%PY%" -m pip install --upgrade pyinstaller mss numpy pillow opencv-python pytesseract pywin32 pydirectinput vgamepad interception-python
if errorlevel 1 goto erro

echo [2/3] Gerando o executavel...
"%PY%" -m PyInstaller --noconfirm --clean --onefile --noconsole ^
  --name PoE2AutoFlask ^
  --collect-all vgamepad ^
  --collect-all interception ^
  --hidden-import win32gui --hidden-import win32api ^
  poe2_autoflask_gui.py
if errorlevel 1 goto erro

echo [3/3] Copiando o Tesseract para junto do .exe (se estiver instalado)...
if exist "C:\Program Files\Tesseract-OCR\tesseract.exe" (
  xcopy /E /I /Y /Q "C:\Program Files\Tesseract-OCR" "dist\Tesseract-OCR" >nul
  echo Tesseract copiado para dist\Tesseract-OCR
) else (
  echo Tesseract nao encontrado - o .exe vai ler so pelo orbe ate voce instalar.
)

echo.
echo Pronto! O programa esta em: %~dp0dist\
echo Leve a pasta "dist" inteira (PoE2AutoFlask.exe + Tesseract-OCR).
pause
exit /b 0

:erro
echo.
echo Deu erro. Veja a mensagem acima.
pause
exit /b 1
