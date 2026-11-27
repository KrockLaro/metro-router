@echo off
REM Обёртка для Task Scheduler'а. Запускает daily_refresh.
setlocal
cd /d "%~dp0.."

REM Проверяем, есть ли виртуальное окружение .venv
if exist ".venv\Scripts\python.exe" (
    set "PYTHON_EXE=%~dp0..\.venv\Scripts\python.exe"
) else (
    REM Если .venv нет, используем глобальный Python, который мы установили
    set "PYTHON_EXE=C:\Users\user\AppData\Local\Programs\Python\Python313\python.exe"
)

REM Запускаем скрипт напрямую через найденный Python
"%PYTHON_EXE%" -m scripts.daily_refresh
exit /b %ERRORLEVEL%