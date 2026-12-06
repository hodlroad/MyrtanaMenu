@echo off
rem Запуск чит-меню без консольного окна
cd /d "%~dp0"
start "" ".venv\Scripts\pythonw.exe" -m archolos_menu
