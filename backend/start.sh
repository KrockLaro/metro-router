#!/bin/bash
set -e  # Останавливаем скрипт при любой ошибке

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

# Загружаем данные из файла, если он есть
if [ -f /app/init.sql ]; then
  echo "Загружаем данные из init.sql..."
  su postgres -c "psql -d metro_router -f /app/init.sql"
fi

# Запускаем FastAPI
echo "Запуск Uvicorn..."
exec uvicorn app.main:app --host 0.0.0.0 --port 3000