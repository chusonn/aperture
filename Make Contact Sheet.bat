@echo off
setlocal
rem --- Drag a folder of images onto this file to build a contact sheet. ---

if "%~1"=="" (
  echo.
  echo   Drag a FOLDER of images onto this file.
  echo   It builds one overview image ^(a grid of thumbnails^) next to the folder.
  echo.
  pause
  exit /b
)

set "SRC=%~1"

echo.
echo   Source: %SRC%
echo.

python "%~dp0contact_sheet.py" "%SRC%"

echo.
pause
