FROM python:3.11-slim

WORKDIR /app

# Устанавливаем PostgreSQL и зависимости
RUN apt-get update && apt-get install -y postgresql postgresql-contrib gcc libpq-dev && rm -rf /var/lib/apt/lists/*

# Устанавливаем Python-библиотеки
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt asyncpg

# Копируем код
COPY . .

# ФИКС: Убираем Windows-переносы строк и делаем скрипт исполняемым
RUN sed -i 's/\r$//' start.sh && chmod +x start.sh

EXPOSE 3000

CMD ["./start.sh"]