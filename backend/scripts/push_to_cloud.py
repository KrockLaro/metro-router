"""Скрипт для принудительной отправки локальной БД в облако Cloady."""
import asyncio
import os
import sys
import logging
from datetime import datetime, date, time

import httpx
from dotenv import load_dotenv

load_dotenv()

from app.db.pool import init_pool, close_pool, get_pool

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(message)s")
log = logging.getLogger("push_to_cloud")


async def push_data():
    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        log.error("DATABASE_URL не задан в .env")
        return

    log.info("Подключение к локальной базе данных...")
    await init_pool(dsn)
    
    url = os.getenv("CLOUD_SYNC_URL", "https://metro-router-jvph1z18-krocklaro.cloady.io/admin/sync-db")
    token = os.getenv("SYNC_TOKEN", "super_secret_password_123")
    
    # Таймаут увеличиваем до 120 секунд (на всякий случай)
    async with httpx.AsyncClient(timeout=120.0) as client:
        try:
            # ШАГ 1: Отправляем очистку таблицы отдельным запросом
            log.info("Очистка таблицы в облаке...")
            resp = await client.post(
                url, 
                json={"sql_dump": "TRUNCATE TABLE schedules RESTART IDENTITY CASCADE;"}, 
                headers={"x-sync-token": token}
            )
            if resp.status_code != 200:
                log.error(f"❌ Ошибка при очистке: {resp.status_code} - {resp.text}")
                return

            # ШАГ 2: Выгружаем данные и шлем чанками по 500
            pool = get_pool()
            async with pool.acquire() as conn:
                rows = await conn.fetch("SELECT * FROM schedules")
                
            if not rows:
                log.warning("В локальной таблице schedules нет данных.")
                return

            def esc(val):
                if val is None: return "NULL"
                if isinstance(val, str): return "'" + val.replace("'", "''") + "'"
                if isinstance(val, (datetime, date)): return f"'{val.isoformat()}'"
                if isinstance(val, time): return f"'{val.isoformat()}'"
                return str(val)

            columns = rows[0].keys()
            cols_str = ", ".join(columns)
            
            chunk_size = 500  # Уменьшили до 500 строк
            total_rows = len(rows)
            total_chunks = (total_rows - 1) // chunk_size + 1
            log.info(f"Всего строк: {total_rows}. Разбиваем на {total_chunks} чанков по {chunk_size}.")

            for i in range(0, total_rows, chunk_size):
                chunk = rows[i:i + chunk_size]
                sql_statements = []
                
                for row in chunk:
                    vals = ", ".join(esc(v) for v in row.values())
                    sql_statements.append(f"INSERT INTO schedules ({cols_str}) VALUES ({vals});")

                sql_dump = "\n".join(sql_statements)
                
                log.info(f"Отправка чанка {i//chunk_size + 1} из {total_chunks}...")
                
                resp = await client.post(
                    url, 
                    json={"sql_dump": sql_dump}, 
                    headers={"x-sync-token": token}, 
                )
                if resp.status_code != 200:
                    log.error(f"❌ Ошибка сервера {resp.status_code}: {resp.text}")
                    return

            log.info("✅ Данные успешно отправлены в облако Cloady!")

        except Exception as e:
            # Теперь мы увидим точный тип ошибки (ReadTimeout, ConnectError и т.д.)
            log.error(f"❌ Ошибка: {type(e).__name__} - {e}")

    await close_pool()

if __name__ == "__main__":
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(push_data())