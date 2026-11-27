#!/bin/bash
set -e

# Запускаем PostgreSQL
service postgresql start

# Ждем, пока база реально начнет принимать подключения
echo "Ожидание запуска PostgreSQL..."
until su postgres -c "pg_isready -q"; do
  sleep 1
done
echo "PostgreSQL готов!"

# Устанавливаем пароль
su postgres -c "psql -c \"ALTER USER postgres PASSWORD 'postgres';\"" || true

# Создаем базу, только если её еще нет
su postgres -c "psql -tc \"SELECT 1 FROM pg_database WHERE datname = 'metro_router'\"" | grep -q 1 || \
su postgres -c "psql -c \"CREATE DATABASE metro_router OWNER postgres;\""

export DATABASE_URL="postgresql://postgres:postgres@localhost:5432/metro_router"

# ПРОВЕРКА: Заливаем init.sql ТОЛЬКО если таблица schedules пуста или не существует
TABLE_EXISTS=$(su postgres -c "psql -d metro_router -tAc \"SELECT to_regclass('public.schedules')\"")
ROWS_COUNT=0

if [ "$TABLE_EXISTS" = "schedules" ]; then
    ROWS_COUNT=$(su postgres -c "psql -d metro_router -tAc \"SELECT COUNT(*) FROM schedules\"")
fi

if [ "$ROWS_COUNT" -eq 0 ]; then
    echo "База пуста. Загружаем начальные данные из init.sql..."
    if [ -f /app/init.sql ]; then
        su postgres -c "psql -d metro_router -f /app/init.sql"
    fi
else
    echo "В базе уже есть $ROWS_COUNT строк. Пропускаем загрузку init.sql, чтобы не затереть данные!"
fi

# Запускаем FastAPI
echo "Запуск Uvicorn..."
exec uvicorn app.main:app --host 0.0.0.0 --port 3000