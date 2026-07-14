@echo off
setlocal
rem --- Drag a folder of images onto this file to batch-resize them. ---

if "%~1"=="" (
  echo.
  echo   Drag a FOLDER of images onto this file.
  echo   It resizes them to fit 1280x900, saves optimized JPGs, and strips EXIF.
  echo.
  pause
  exit /b
)

set "SRC=%~1"
set "DST=%~dp1%~n1_resized"

echo.
echo   Source: %SRC%
echo   Output: %DST%
echo.

python "%~dp0batch_images.py" "%SRC%" "%DST%" --fit 1280x900 --format jpg --quality 88 --strip-exif

echo.
pause
