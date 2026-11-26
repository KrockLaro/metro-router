@echo off
chcp 65001 > nul

cd /d "C:\Users\user\metro-router\backend"

set "PYTHON_EXE=C:\Users\user\AppData\Local\Programs\Python\Python313\python.exe"

echo Проверка Python:
"%PYTHON_EXE%" --version
echo.

set "YANDEX_RASP_API_KEY=49e3bde1-910d-47e2-84c8-00b03903fceb
set "DATABASE_URL=postgresql://postgres:open882213@127.0.0.1:5432/metro_router"
set "REDIS_URL=redis://localhost:6379"

echo Запуск синхронизации...
"%PYTHON_EXE%" -m scripts.daily_refresh