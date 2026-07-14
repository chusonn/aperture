@echo off
rem --- Starts Aperture in server mode (HEIC + real on-disk folders). ---
rem A browser tab opens automatically. Keep this window open while you work;
rem close it (or press Ctrl+C) to stop the server.
py "%~dp0server.py"
