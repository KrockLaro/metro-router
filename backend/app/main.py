import os
import logging
from contextlib import asynccontextmanager
from typing import Optional
from datetime import datetime, time

from fastapi import FastAPI, Header, HTTPException
from fastapi import Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from app.db.pool import init_pool, close_pool, get_pool
from app.api import route as route_api
from app.api import station as station_api

logging.basicConfig(level=logging.INFO)
log = logging.getLogger(__name__)

# Модель для принимаемых данных
class SyncPayload(BaseModel):
    sql_dump: str

# Секретный ключ (совпадает с тем, что в daily_refresh.py)
SECRET_TOKEN = os.getenv("SYNC_TOKEN", "super_secret_password_123")


@asynccontextmanager
async def lifespan(app: FastAPI):
    dsn = os.environ.get("DATABASE_URL")
    if dsn:
        log.info("Инициализация пула подключений к базе данных...")
        try:
            await init_pool(dsn)
            log.info("Пул подключений успешно создан.")
        except Exception as e:
            log.exception("Ошибка подключения к БД:")
    else:
        log.warning("ВНИМАНИЕ: Переменная DATABASE_URL не задана в окружении!")

    yield

    log.info("Закрытие пула подключений к базе данных...")
    await close_pool()


app = FastAPI(
    title="Маршрутизатор API",
    description="Бэкенд для построения маршрутов электричек",
    version="1.0.0",
    lifespan=lifespan
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(route_api.router)

try:
    app.include_router(station_api.router)
except Exception as e:
    log.warning(f"Не удалось подключить station_api: {e}")


@app.get("/health")
def health_check():
    return {"status": "ok", "service": "metro-router-api"}

@app.get("/admin/stats")
async def get_stats(station_id: str = None):
    pool = get_pool()
    if not pool:
        return {"error": "Pool not initialized"}
    async with pool.acquire() as conn:
        total = await conn.fetchval("SELECT COUNT(*) FROM schedules")
        stations = await conn.fetchval("SELECT COUNT(DISTINCT station_id) FROM schedules")
        res = {"total_rows": total, "unique_stations": stations}
        
        if station_id:
            count = await conn.fetchval("SELECT COUNT(*) FROM schedules WHERE station_id = $1", station_id)
            res["specific_station"] = {"id": station_id, "count": count}
            
    return res

# --- НОВЫЙ ЭНДПОИНТ ДЛЯ СИНХРОНИЗАЦИИ С ЛОКАЛЬНЫМ КОМПЬЮТЕРОМ ---
@app.post("/admin/sync-db")
async def sync_db(request: Request, x_sync_token: Optional[str] = Header(None)):
    if x_sync_token != SECRET_TOKEN:
        raise HTTPException(status_code=403, detail="Доступ запрещен. Неверный токен.")

    pool = get_pool()
    if not pool:
        raise HTTPException(status_code=500, detail="Пул БД не инициализирован")

    try:
        body = await request.json()
        records = body.get("records", [])
        truncate = body.get("truncate", False)
        
        if not records:
            return {"status": "ok", "message": "Нет данных"}

        columns = list(records[0].keys())
        
        tuples = []
        for r in records:
            row_vals = []
            for c in columns:
                val = r[c]
                if val is not None:
                    if c in ('departure', 'arrival'):
                        # Превращаем строку "HH:MM:SS" обратно во время
                        row_vals.append(time.fromisoformat(val))
                    elif c == 'fetched_at':
                        # Обрабатываем возможный суффикс 'Z' для совместимости
                        if val.endswith('Z'):
                            val = val[:-1] + '+00:00'
                        row_vals.append(datetime.fromisoformat(val))
                    else:
                        row_vals.append(val)
                else:
                    row_vals.append(None)
            tuples.append(tuple(row_vals))

        log.info(f"Получено {len(tuples)} строк. Начинаю запись через COPY...")

        async with pool.acquire() as conn:
            async with conn.transaction():
                if truncate:
                    await conn.execute("TRUNCATE TABLE schedules RESTART IDENTITY CASCADE")
                
                await conn.copy_records_to_table(
                    'schedules',
                    records=tuples,
                    columns=columns
                )
                
        log.info(f"✅ Успешно вставлено {len(tuples)} строк через COPY.")
        return {"status": "success", "message": f"Вставлено {len(tuples)} строк"}
    except Exception as e:
        log.exception("Ошибка синхронизации БД")
        raise HTTPException(status_code=500, detail=str(e))