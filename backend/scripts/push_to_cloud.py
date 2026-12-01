"""Скрипт для принудительной отправки локальной БД в облако Cloady (через COPY)."""
import asyncio
import os
import sys
import logging
import datetime

import httpx
from dotenv import load_dotenv

load_dotenv()

from app.db.pool import init_pool, close_pool, get_pool

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(message)s")
log = logging.getLogger("push_to_cloud")

# <--- ДОБАВЛЕНО: Функция для конвертации дат и времени в строки
def serialize_row(row):
    new_row = {}
    for k, v in row.items():
        if isinstance(v, (datetime.datetime, datetime.date, datetime.time)):
            new_row[k] = v.isoformat()
        else:
            new_row[k] = v
    return new_row


async def push_data():
    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        log.error("DATABASE_URL не задан в .env")
        return

    log.info("Подключение к локальной базе данных...")
    await init_pool(dsn)
    
    url = os.getenv("CLOUD_SYNC_URL", "https://metro-router-jvph1z18-krocklaro.cloady.io/admin/sync-db")
    token = os.getenv("SYNC_TOKEN", "super_secret_password_123")
    
    async with httpx.AsyncClient(timeout=180.0) as client:
        try:
            pool = get_pool()
            async with pool.acquire() as conn:
                raw_records = await conn.fetch("SELECT * FROM schedules")
                # <--- ИСПОЛЬЗУЕМ ФУНКЦИЮ ОЧИСТКИ ЗДЕСЬ
                records = [serialize_row(dict(r)) for r in raw_records]
                
            if not records:
                log.warning("В локальной таблице schedules нет данных.")
                return

            chunk_size = 5000
            total_rows = len(records)
            total_chunks = (total_rows - 1) // chunk_size + 1
            log.info(f"Всего строк: {total_rows}. Разбиваем на {total_chunks} чанков по {chunk_size}.")

            for i in range(0, total_rows, chunk_size):
                chunk = records[i:i + chunk_size]
                
                payload = {
                    "truncate": (i == 0),
                    "records": chunk
                }
                
                log.info(f"Отправка чанка {i//chunk_size + 1} из {total_chunks}...")
                
                resp = await client.post(
                    url, 
                    json=payload, 
                    headers={"x-sync-token": token}, 
                )
                if resp.status_code != 200:
                    log.error(f"❌ Ошибка сервера {resp.status_code}: {resp.text}")
                    return

            log.info("✅ Данные успешно отправлены в облако Cloady!")

        except Exception as e:
            log.error(f"❌ Ошибка: {type(e).__name__} - {e}")

    await close_pool()

if __name__ == "__main__":
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(push_data())