@echo off
chcp 65001 > nul

:: Переходим в папку backend
cd /d "C:\Users\user\metro-router\backend"

:: ЗАДАЕМ ПЕРЕМЕННЫЕ
set "YANDEX_RASP_API_KEY=49e3bde1-910d-47e2-84c8-00b03903fceb"
set "DATABASE_URL=postgresql://postgres:open882213@127.0.0.1:5432/metro_router"
set "REDIS_URL=redis://localhost:6379"

echo Запуск скрипта...

:: ВОТ ГЛАВНАЯ СТРОКА (полный путь к Python в кавычках)
"C:\Users\user\AppData\Local\Programs\Python\Python313\python.exe" -m scripts.daily_refresh

:: Для теста оставьте pause, чтобы окно не закрылось
echo.
echo Скрипт завершен.
pause