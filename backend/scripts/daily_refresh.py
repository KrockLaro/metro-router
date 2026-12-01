"""Ежедневное обновление расписаний по ротации дней недели."""
from __future__ import annotations

import asyncio
import logging
import os
import sys
from datetime import datetime, date, time
from pathlib import Path
import sys
import httpx
from dotenv import load_dotenv
load_dotenv()

from app.db.pool import init_pool, close_pool, get_pool
from app.schedule.directions import DIRECTIONS, WEEKLY_ROTATION
from app.schedule.worker import fetch_one_station_multi_day, coverage_dates
from app.schedule.yandex_client import QuotaExceeded
from app.schedule.repository import MSK

QUOTA_SOFT_LIMIT = 450
DAILY_LIMIT = 500

LOG_DIR = Path(__file__).resolve().parent.parent / "logs"
LOG_DIR.mkdir(exist_ok=True)
LOG_FILE = LOG_DIR / "daily_refresh.log"

_fmt = "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s"
logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format=_fmt,
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(LOG_FILE, encoding="utf-8"),
    ],
    force=True,
)
log = logging.getLogger("daily_refresh")


async def _current_usage() -> int:
    pool = get_pool()
    async with pool.acquire() as conn:
        used = await conn.fetchval(
            "SELECT requests FROM api_usage WHERE day = $1",
            datetime.now(MSK).date(),
        ) or 0
    return used


async def refresh_direction(direction_id: str) -> int:
    d = DIRECTIONS.get(direction_id)
    if not d:
        log.warning("Неизвестное направление: %s — пропускаю", direction_id)
        return 0

    stations = d.get("stations") or []
    if not stations:
        log.info("Направление '%s' (%s): станции ещё не заданы — пропускаю", d.get("name", direction_id), direction_id)
        return 0

    used = await _current_usage()
    if used >= QUOTA_SOFT_LIMIT:
        log.warning("Использовано %d/%d запросов — пропускаю '%s' до завтра", used, DAILY_LIMIT, direction_id)
        return 0

    on_dates = coverage_dates()
    log.info("Направление '%s' (%s): %d станций, дни %s", d.get("name", direction_id), direction_id, len(stations), [dt.isoformat() for dt in on_dates])

    total = 0
    for sid in stations:
        if total % 10 == 0:
            used = await _current_usage()
            if used >= DAILY_LIMIT:
                log.error("Квота исчерпана (%d/%d) — прерываю '%s'", used, DAILY_LIMIT, direction_id)
                raise QuotaExceeded(f"Daily limit reached ({used}/{DAILY_LIMIT})")

        try:
            total += await fetch_one_station_multi_day(ctx=None, station_id=sid, line_id=d["line_id"], on_dates=on_dates)
        except QuotaExceeded:
            raise
        except Exception:
            log.exception("Ошибка фетча станции %s — пропускаю", sid)

    log.info("Направление '%s': всего %d рейсов", direction_id, total)
    return total


async def upload_to_cloud() -> None:
    """Берет все данные из локальной таблицы schedules и отправляет их на Cloady ЧАНКАМИ."""
    log.info("=" * 70)
    log.info("Начинаю выгрузку данных в облако Cloady...")
    
    pool = get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch("SELECT * FROM schedules")
        
    if not rows:
        log.warning("Нет данных в таблице schedules для отправки.")
        return

    def esc(val):
        if val is None: return "NULL"
        if isinstance(val, str): return "'" + val.replace("'", "''") + "'"
        if isinstance(val, (datetime, date)): return f"'{val.isoformat()}'"
        if isinstance(val, time): return f"'{val.isoformat()}'"
        return str(val)

    url = os.getenv("CLOUD_SYNC_URL", "https://metro-router-jvph1z18-krocklaro.cloady.io/admin/sync-db")
    token = os.getenv("SYNC_TOKEN", "super_secret_password_123")

    async with httpx.AsyncClient(timeout=120.0) as client:
        # 1. Сначала отдельно очищаем таблицу на сервере (чтобы не пихать это в чанки)
        try:
            log.info("Очистка таблицы на сервере...")
            resp = await client.post(url, json={"sql_dump": "TRUNCATE TABLE schedules CASCADE;"}, headers={"x-sync-token": token})
            if resp.status_code != 200:
                log.error(f"❌ Ошибка очистки: {resp.text}")
                return
        except Exception as e:
            log.error(f"❌ Сетевая ошибка при очистке: {e}")
            return

        # 2. Отправляем данные чанками по 1000 строк
        columns = rows[0].keys()
        cols_str = ", ".join(columns)
        chunk_size = 1000 
        total_rows = len(rows)
        
        log.info(f"Всего строк: {total_rows}. Будет отправлено {(total_rows-1)//chunk_size + 1} чанков.")

        for i in range(0, total_rows, chunk_size):
            chunk = rows[i:i + chunk_size]
            sql_statements = []
            
            for row in chunk:
                vals = ", ".join(esc(v) for v in row.values())
                # Добавляем ON CONFLICT, чтобы избежать дублей, если чанк пришлось переотправить
                sql_statements.append(
                    f"INSERT INTO schedules ({cols_str}) VALUES ({vals}) "
                    f"ON CONFLICT (station_id, thread_uid, departure) DO UPDATE SET "
                    f"days_mask = EXCLUDED.days_mask, fetched_at = EXCLUDED.fetched_at;"
                )

            sql_dump = "\n".join(sql_statements)
            
            try:
                log.info(f"Отправка чанка {i//chunk_size + 1} из {(total_rows-1)//chunk_size + 1}...")
                resp = await client.post(
                    url, 
                    json={"sql_dump": sql_dump}, 
                    headers={"x-sync-token": token}, 
                )
                if resp.status_code != 200:
                    log.error(f"❌ Сервер вернул ошибку {resp.status_code} на чанке {i//chunk_size + 1}: {resp.text}")
                    # Не делаем return, пытаемся спасти остальные данные
            except Exception as e:
                log.error(f"❌ Сетевая ошибка на чанке {i//chunk_size + 1}: {e}")

    log.info("✅ Процесс выгрузки завершен (проверьте логи выше на наличие ошибок)!")


async def main() -> None:
    started = datetime.now(MSK)
    weekday = started.weekday()
    weekday_name = ["Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье"][weekday]
    directions = WEEKLY_ROTATION.get(weekday, [])

    log.info("=" * 70)
    log.info("Daily refresh запущен: %s МСК, %s", started.strftime("%Y-%m-%d %H:%M"), weekday_name)
    log.info("По ротации сегодня: %s", directions or "(пусто)")

    if not directions:
        log.info("Нет направлений на сегодня — выходим")
        return

    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        log.error("DATABASE_URL не задан. Проверь backend/.env")
        sys.exit(1)

    await init_pool(dsn)

    grand_total = 0
    failed: list[str] = []
    skipped: list[str] = []

    try:
        for direction_id in directions:
            used = await _current_usage()
            if used >= QUOTA_SOFT_LIMIT:
                skipped.append(direction_id)
                log.warning("Квота на пределе (%d/%d) — '%s' переносится", used, DAILY_LIMIT, direction_id)
                continue

            try:
                n = await refresh_direction(direction_id)
                if n == 0:
                    skipped.append(direction_id)
                else:
                    grand_total += n
            except QuotaExceeded:
                failed.append(direction_id)
                log.error("Квота исчерпана — прерываю оставшиеся направления")
                break
            except Exception:
                failed.append(direction_id)
                log.exception("Упало направление %s", direction_id)

        used_end = await _current_usage()
        
        # --- ВЫЗЫВАЕМ ОТПРАВКУ В ОБЛАКО ПОСЛЕ УСПЕШНОГО ПАРСИНГА ---
        await upload_to_cloud()
        
    finally:
        await close_pool()

    finished = datetime.now(MSK)
    duration = (finished - started).total_seconds()
    log.info("Daily refresh завершён: %s МСК, %.1f сек, всего %d рейсов, квота %d/%d", finished.strftime("%Y-%m-%d %H:%M"), duration, grand_total, used_end, DAILY_LIMIT)
    
    if skipped:
        log.info("Пропущено: %s", ", ".join(skipped))
    if failed:
        log.warning("С ошибками: %s", ", ".join(failed))
        sys.exit(2)


if __name__ == "__main__":
   if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
        
asyncio.run(main())