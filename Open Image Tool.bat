@echo off
rem --- Opens the Batch Image Tool GUI. Double-click this if the .pyw won't open. ---
rem Uses the py launcher's windowless interpreter, then closes this window.
start "" pyw "%~dp0image_tool.pyw"
