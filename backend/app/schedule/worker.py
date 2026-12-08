"""arq worker: cron-задача + ручной запуск фетча расписаний."""
from __future__ import annotations

from dotenv import load_dotenv
load_dotenv()

import logging
import os
from datetime import date, datetime, timedelta

from arq import cron
from arq.connections import RedisSettings

from ..db.pool import init_pool, close_pool
from ..core.network import _STATIONS as _STATIONS_LIST
from .directions import DIRECTIONS, WEEKLY_ROTATION
from .yandex_codes import YANDEX_STATION_CODES
from .yandex_client import fetch_station_schedule, QuotaExceeded
from .repository import upsert_schedule_rows

log = logging.getLogger(__name__)
logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
)


# ──────────────────────── Справочник направлений ──────────
_NAME_TO_DIR: dict[str, str] = {}

# 1) Из directions.py — реальные станции, что фетчим
for _dir_id, _d in DIRECTIONS.items():
    for _sid in _d.get("stations", []):
        for _sid_actual, _name_actual in _STATIONS_LIST:
            if _sid_actual == _sid:
                _NAME_TO_DIR[_name_actual.lower()] = _dir_id
                break

# 2) Алиасы вокзалов — Яндекс пишет иначе, чем наши _STATIONS
_VOKZAL_ALIASES: dict[str, str] = {
    "москва (ярославский вокзал)":    "yaroslavskoye",
    "москва (казанский вокзал)":      "kazanskoye",
    "москва (ленинградский вокзал)":  "leningradskoye",
    "москва (курский вокзал)":        "kurskoye",
    "москва (павелецкий вокзал)":     "paveletskoye",
    "москва (белорусский вокзал)":    "belorusskoye",
    "москва (киевский вокзал)":       "kiyevskoye",
    "москва (савёловский вокзал)":    "savyolovskoye",
    "площадь трёх вокзалов (каланчёвская)": "kurskoye",
}
_NAME_TO_DIR.update(_VOKZAL_ALIASES)

# 3) Хабы МЦД-3 / МЦД-4 и другие конечные
_MCD_HUBS: dict[str, str] = {
    "зеленоград-крюково":  "leningradskoye",
    "ипподром":            "kazanskoye",
    "апрелевка":           "kiyevskoye",
    "железнодорожная":     "gorkovskoye",
    "крутое":              "gorkovskoye",
    "владимир":            "gorkovskoye",
    "орехово-зуево":       "gorkovskoye",
}
_NAME_TO_DIR.update(_MCD_HUBS)

# Позиция станции в направлении: {lowercased_name: (dir_id, index)}
_NAME_TO_POSITION: dict[str, tuple[str, int]] = {}
for _dir_id, _d in DIRECTIONS.items():
    for _idx, _sid in enumerate(_d.get("stations", [])):
        for _sid_actual, _name_actual in _STATIONS_LIST:
            if _sid_actual == _sid:
                _NAME_TO_POSITION[_name_actual.lower()] = (_dir_id, _idx)
                break

# Алиасы вокзалов — тоже с индексами (вокзал всегда индекс 0)
for _name, _dir in _VOKZAL_ALIASES.items():
    _NAME_TO_POSITION[_name] = (_dir, 0)

# МЦД-хабы — без индекса, ставим -1
for _name, _dir in _MCD_HUBS.items():
    _NAME_TO_POSITION.setdefault(_name, (_dir, -1))


# ──────────────────────── Классификация ──────────────────
def classify_train(number: str, origin: str, destination: str) -> str:
    """Тип поезда: 'aeroexpress' | 'mcd' | 'express' | 'local'."""
    n = (number or "").strip()
    route = f"{origin} {destination}".lower()

    if "аэропорт домодедово" in route:
        if n.startswith("7"):
            return "aeroexpress"
        return "local"

    if "аэропорт шереметьево" in route or "аэропорт внуково" in route:
        return "aeroexpress"

    if n.startswith("7"):
        dir_origin = _NAME_TO_DIR.get((origin or "").lower())
        dir_dest = _NAME_TO_DIR.get((destination or "").lower())
        if dir_origin and dir_dest and dir_origin != dir_dest:
            return "mcd"
        return "express"

    return "local"

def classify_direction(station_id: str, origin: str, destination: str) -> str:
    """Направление поезда для конкретной станции."""
    our_pos = _NAME_TO_POSITION.get(station_id)
    if not our_pos:
        if "москв" in (destination or "").lower():
            return "to_moscow"
        return "from_moscow"

    our_dir, our_idx = our_pos
    origin_pos = _NAME_TO_POSITION.get((origin or "").lower())
    dest_pos = _NAME_TO_POSITION.get((destination or "").lower())

    if origin_pos == our_pos:
        if dest_pos and dest_pos[0] == our_dir:
            return "from_moscow" if dest_pos[1] > our_idx else "to_moscow"
        return "from_moscow"

    if dest_pos == our_pos:
        return "to_moscow"

    if dest_pos and dest_pos[0] == our_dir:
        return "from_moscow" if dest_pos[1] > our_idx else "to_moscow"

    if origin_pos and origin_pos[0] == our_dir:
        return "to_moscow" if origin_pos[1] > our_idx else "from_moscow"

    if "москв" in (destination or "").lower():
        return "to_moscow"
    if "москв" in (origin or "").lower():
        return "from_moscow"
    return "from_moscow"


# ──────────────────────── Даты покрытия ──────────────────
def _nearest_weekday(target: int) -> date:
    """Ближайшая дата с указанным днём недели (0=Пн..6=Вс)."""
    today = date.today()
    delta = (target - today.weekday()) % 7
    return today + timedelta(days=delta)

def coverage_dates() -> list[tuple[date, int]]:
    """Возвращает дату и маску дней, которую нужно применить."""
    weekdays_mask = 31    # Будни: Пн-Пт (биты 0-4)
    saturday_mask = 1 << 5  # Суббота: бит 5 (32)
    sunday_mask = 1 << 6    # Воскресенье: бит 6 (64)
    
    return [
        (_nearest_weekday(0), weekdays_mask),
        (_nearest_weekday(5), saturday_mask),
        (_nearest_weekday(6), sunday_mask),
    ]


# ──────────────────────── Парсер ─────────────────────────
def _parse_one_item(
    item: dict, station_id: str, line_id: str, on_date: date, forced_mask: int = None
) -> dict | None:
    """Парсит один рейс."""
    thread = item.get("thread") or {}
    dep_iso = item.get("departure")
    if not dep_iso:
        return None

    dep_dt = datetime.fromisoformat(dep_iso.replace("Z", "+00:00"))
    arr_iso = item.get("arrival")
    arr_dt = (
        datetime.fromisoformat(arr_iso.replace("Z", "+00:00"))
        if arr_iso else None
    )

    title = thread.get("title") or ""
    parts = title.split(" — ")
    origin = parts[0].strip() if parts else "—"
    dest = parts[-1].strip() if len(parts) > 1 else "—"

    direction = classify_direction(station_id, origin, dest)
    number = thread.get("number") or ""
    train_type = classify_train(number, origin, dest)

    return {
        "station_id": station_id,
        "line_id": line_id,
        "thread_uid": thread.get("uid") or dep_iso,
        "train_number": number or "—",
        "train_type": train_type,
        "origin": origin or "—",
        "destination": dest or "—",
        "direction": direction,
        "departure": dep_dt.time(),
        "arrival": arr_dt.time() if arr_dt else None,
        "days_mask": forced_mask if forced_mask is not None else (1 << on_date.weekday()),
        "platform": item.get("platform"),
        "track": item.get("track"),
    }


# ──────────────────────── Фетч одной станции ─────────────
async def fetch_one_station_multi_day(
    ctx, station_id: str, line_id: str, on_dates: list[tuple[date, int]]
) -> int:
    """Фетчит станцию на несколько дней, объединяет days_mask."""
    yandex_code = YANDEX_STATION_CODES.get(station_id)
    if not yandex_code:
        log.warning("Нет Яндекс-кода для %s — пропускаю", station_id)
        return 0

    by_uid: dict[str, dict] = {}

    for on_date, forced_mask in on_dates:
        try:
            # Передаем ТОЛЬКО дату, а не кортеж
            payload = await fetch_station_schedule(yandex_code, on_date)
        except QuotaExceeded:
            raise
        except Exception:
            log.exception(
                "Ошибка фетча %s на %s — пропускаю день",
                station_id, on_date,
            )
            continue

        for item in payload.get("schedule", []) or []:
            row = _parse_one_item(item, station_id, line_id, on_date, forced_mask=forced_mask)
            if not row:
                continue
            uid = row["thread_uid"]
            if uid in by_uid:
                by_uid[uid]["days_mask"] |= row["days_mask"]
            else:
                by_uid[uid] = row

    rows = list(by_uid.values())
    n = await upsert_schedule_rows(rows)
    log.info(
        "Сохранено %d рейсов для %s (по %d дням)",
        n, station_id, len(on_dates),
    )
    return n


async def fetch_one_station(ctx, station_id: str, line_id: str) -> int:
    """Одностаничный фетч на сегодня."""
    # Формируем список с одним кортежем для текущего дня
    today = date.today()
    return await fetch_one_station_multi_day(
        ctx, station_id, line_id, [(today, 1 << today.weekday())]
    )


# ──────────────────────── Направление ────────────────────
async def fetch_direction(ctx, direction_id: str) -> int:
    d = DIRECTIONS.get(direction_id)
    if not d:
        log.warning("Неизвестное направление %s", direction_id)
        return 0

    on_dates = coverage_dates()
    # ИСПРАВЛЕНО: Теперь берем dt[0] (саму дату), так как on_dates — это кортежи
    log.info(
        "Направление %s: дни %s",
        direction_id, [dt[0].isoformat() for dt in on_dates],
    )

    total = 0
    for sid in d["stations"]:
        try:
            total += await fetch_one_station_multi_day(
                ctx, sid, d["line_id"], on_dates
            )
        except QuotaExceeded:
            log.error("Стоп по квоте на станции %s", sid)
            raise
        except Exception:
            log.exception("Ошибка при фетче станции %s", sid)

    log.info("Направление %s: всего %d рейсов", direction_id, total)
    return total


# ──────────────────────── Cron ───────────────────────────
async def daily_rotation(ctx):
    weekday = datetime.now().weekday()
    dirs = WEEKLY_ROTATION.get(weekday, [])
    log.info("День недели %d: обрабатываю %s", weekday, dirs)
    for d_id in dirs:
        try:
            await fetch_direction(ctx, d_id)
        except QuotaExceeded:
            log.error("Квота исчерпана, остальное — завтра")
            return


# ──────────────────────── arq настройки ──────────────────
async def startup(ctx):
    dsn = os.environ["DATABASE_URL"]
    ctx["pool"] = await init_pool(dsn)
    log.info("Worker started")

async def shutdown(ctx):
    await close_pool()
    log.info("Worker stopped")

REDIS_SETTINGS = RedisSettings.from_dsn(
    os.getenv("REDIS_URL", "redis://127.0.0.1:6379/0")
)

class WorkerSettings:
    functions = [
        fetch_direction,
        fetch_one_station,
        fetch_one_station_multi_day,
    ]
    cron_jobs = [
        cron(daily_rotation, hour=3, minute=0),
    ]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = REDIS_SETTINGS
    max_jobs = 3
    job_timeout = 600