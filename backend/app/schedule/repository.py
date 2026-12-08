"""Запросы к таблице schedules."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from ..db.pool import get_pool
from ..core.network import _STATIONS

# Московское время
MSK = timezone(timedelta(hours=3))

# --- Словари для умного определения направлений и МЦД ---
STATION_NAME_TO_ID = {name: sid for sid, name in _STATIONS}

def _match_station_id(name: str) -> str:
    """Находит ID станции по ее названию (для парсинга origin/destination)."""
    if not name: return ""
    if name in STATION_NAME_TO_ID: return STATION_NAME_TO_ID[name]
    # Обрабатываем длинные названия вокзалов от Яндекса
    for vokzal, sid in [
        ("Белорус", "m_bel"), ("Савёл", "m_sav"), ("Курск", "m_kursk"),
        ("Рижск", "m_riga"), ("Ленинград", "m_len"), ("Казан", "m_kaz"),
        ("Киев", "m_kiev"), ("Ярослав", "m_yar"), ("Павелец", "m_pav")
    ]:
        if vokzal in name: return sid
    return ""

# Маршруты МЦД (Лобня-Одинцово, Нахабино-Подольск и т.д.)
MCD_ROUTES = {
    frozenset(("lobnya", "odintsovo")): "mcd1",
    frozenset(("nahabino", "podolsk")): "mcd2",
    frozenset(("zelenograd_krukovo", "ippodrom")): "mcd3",
    frozenset(("zelenograd_krukovo", "ramenskoye")): "mcd3",
    frozenset(("aprelevka", "zheleznodorozhnaya")): "mcd4",
}

# Деление станций МЦД на две стороны (А - до Москвы, В - после Москвы)
MCD_SIDES = {
    'mcd1': {
        'A': {'lobnya', 'sheremetyevskaya', 'hlebnikovo', 'vodniki', 'dolgoprudnaya', 'novodachnaya', 'mark', 'lianozovo', 'beskudnikovo', 'degunino', 'okruzhnaya', 'timiryazevskaya', 'm_sav'},
        'B': {'m_bel', 'begovaya', 'testovskaya', 'fili', 'slavyansky_bulvar', 'kuntsevskaya', 'rabochiy_poselok', 'setun', 'nemchinovka', 'skolkovo', 'bakovka', 'odintsovo'}
    },
    'mcd2': {
        'A': {'nahabino', 'anikeevka', 'opalikha', 'krasnogorskaya', 'pavshino', 'penyagino', 'volokolamskaya', 'trikotazhnaya', 'tushinskaya', 'shchukinskaya', 'streshnevo', 'krasny_balties', 'grazhdanskaya', 'dmitrovskaya', 'marya_roshcha', 'rizhskaya'},
        'B': {'ploshchad_trekh_vokzalov', 'm_kursk', 'moskva_tovarnaya', 'kalitniki', 'novokhokhlovskaya', 'tekstilshchiki', 'pechatniki', 'lyublino', 'depo_kursk', 'pererva', 'kuryanovo', 'moskvorechye', 'tsaritsyno', 'pokrovskoe', 'krasny_stroitel', 'bittsa', 'butovo', 'shcherbinka', 'ostafyevo', 'silikatnaya', 'podolsk'}
    },
    'mcd3': {
        'A': {'zelenograd_krukovo', 'malino', 'firsanovskaya', 'shodnya', 'podrezkovo', 'novopodrezkovo', 'molzhaninovo', 'himki', 'levoberezhnaya', 'hovrino', 'grachyovskaya', 'mosselsmash', 'likhobory', 'petrovsko_razumovskaya', 'ostankino', 'mitkovo'},
        'B': {'elektrozavodskaya', 'sortirovochnaya', 'aviamotornaya', 'andronovka', 'perovo', 'plyushchevo', 'veshnyaki', 'vykhino', 'kosino', 'ukhtomskaya', 'lyubertsy1', 'panki', 'tomilino', 'kraskovo', 'malakhovka', 'udelnaya', 'bykovo', 'ilyinskaya', 'otdykh', 'kratovo', 'eseninskaya', 'fabrichnaya', 'ramenskoye', 'ippodrom'}
    },
    'mcd4': {
        'A': {'aprelevka', 'pobeda', 'krekshino', 'sanino', 'kokoshkino', 'tolstopaltsevo', 'lesnoy_gorodok', 'vnukovo', 'michurinets', 'peredelkino', 'solnechnaya', 'meshcherskaya', 'ochakovo', 'aminievskaya', 'matveevskaya', 'minskaya', 'poklonnaya', 'kutuzovskaya_4', 'testovskaya', 'm_bel', 'm_sav'},
        'B': {'marya_roshcha', 'ploshchad_trekh_vokzalov', 'm_kursk', 'moskva_tovarnaya', 'nizhegorodskaya', 'chukhlinka', 'kuskovo', 'novogireevo', 'reutov', 'nikolskoe', 'saltykovskaya', 'kuchino', 'olgino', 'zheleznodorozhnaya'}
    }
}
# -----------------------------------------------------------

_NUM = r"\d+[а-яё]?"
_PLATFORM_RE = re.compile(rf"({_NUM})\s*пл(?:атф)?\b|пл(?:атф)?\.?\s*({_NUM})\b", re.IGNORECASE)
_TRACK_RE = re.compile(rf"({_NUM})\s*путь\b|путь\s*({_NUM})\b", re.IGNORECASE)

def _parse_platform(raw: str | None) -> tuple[str | None, str | None]:
    if not raw: return None, None
    pm = _PLATFORM_RE.search(raw)
    tm = _TRACK_RE.search(raw)
    platform_num = (pm.group(1) or pm.group(2)) if pm else None
    track_num = (tm.group(1) or tm.group(2)) if tm else None
    return platform_num, track_num

def _short(name: str) -> str:
    replacements = {
        "Москва (Ярославский вокзал)": "Москва Яросл.",
        "Москва (Павелецкий вокзал)":  "Москва Павел.",
        "Москва (Курский вокзал)":     "Москва Курск.",
        "Москва (Казанский вокзал)":   "Москва Каз.",
        "Москва (Белорусский вокзал)": "Москва Бел.",
        "Москва (Киевский вокзал)":    "Москва Киев.",
        "Москва (Савеловский вокзал)": "Москва Сав.",
        "Москва (Ленинградский вокзал)": "Москва Лен.",
        "аэропорт Домодедово":          "Аэропорт Дмд.",
        "Аэропорт Домодедово":          "Аэропорт Дмд.",
    }
    return replacements.get(name, name)


async def upsert_schedule_rows(rows: list[dict]) -> int:
    if not rows: return 0
    columns = ["station_id", "line_id", "thread_uid", "train_number", "train_type", "origin", "destination", "direction", "departure", "arrival", "days_mask", "platform", "track"]
    tuples = [tuple(row[c] for c in columns) for row in rows]
    pool = get_pool()
    async with pool.acquire() as conn:
        await conn.executemany(
            """
            INSERT INTO schedules (station_id, line_id, thread_uid, train_number, train_type, origin, destination, direction, departure, arrival, days_mask, platform, track) 
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13)
            ON CONFLICT (station_id, thread_uid, departure) DO UPDATE SET
                train_type = EXCLUDED.train_type, origin = EXCLUDED.origin, destination = EXCLUDED.destination,
                direction = EXCLUDED.direction, arrival = EXCLUDED.arrival, days_mask = EXCLUDED.days_mask,
                platform = EXCLUDED.platform, track = EXCLUDED.track, fetched_at = now()
            """,
            tuples,
        )
    return len(tuples)


async def get_upcoming_departures(station_id: str, limit: int = 3) -> dict | None:
    now = datetime.now(MSK)
    now_time = now.time()
    wd = now.weekday()
    
    # ФИКС: Явное определение маски дней недели
    # Так как worker.py сохраняет будние дни с маской Понедельника (1),
    # мы должны искать по этой маске во все будние дни.
    if wd < 5:
        weekday_bit = 1    # Понедельник (бит 0) для Пн-Пт
    elif wd == 5:
        weekday_bit = 32   # Суббота (бит 5)
    else:
        weekday_bit = 64   # Воскресенье (бит 6)

    pool = get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT
                thread_uid, train_number, train_type, origin, destination,
                direction, departure, platform, track,
                EXTRACT(EPOCH FROM (departure - $2::time)) / 60 AS minutes
            FROM schedules
            WHERE station_id = $1
              AND (days_mask & $3) <> 0
              AND departure >= $2::time
            ORDER BY departure
            LIMIT $4
            """,
            station_id, now_time, weekday_bit, limit * 6,
        )

    if not rows:
        async with pool.acquire() as conn:
            exists = await conn.fetchval("SELECT 1 FROM schedules WHERE station_id = $1 LIMIT 1", station_id)
        if not exists: return None
        return {"station_id": station_id, "to_moscow": [], "from_moscow": []}

        to_moscow: list[dict] = []
    from_moscow: list[dict] = []

    for r in rows:
        platform_num, track_num = _parse_platform(r["platform"])

        # --- УМНАЯ ЛОГИКА ОПРЕДЕЛЕНИЯ ТИПА И НАПРАВЛЕНИЯ ---
        o_id = _match_station_id(r["origin"])
        d_id = _match_station_id(r["destination"])

        train_type = r["train_type"]
        direction = r["direction"]

        # 1. Определяем МЦД по маршруту (Лобня-Одинцово и т.д.)
        route_set = frozenset((o_id, d_id))
        mcd_line = MCD_ROUTES.get(route_set)

        if mcd_line:
            train_type = "mcd"
            sides = MCD_SIDES[mcd_line]
            if o_id in sides["A"] and d_id in sides["B"]:
                direction = "to_moscow" if station_id in sides["A"] else "from_moscow"
            elif o_id in sides["B"] and d_id in sides["A"]:
                direction = "to_moscow" if station_id in sides["B"] else "from_moscow"

        # 2. ЖЕСТКАЯ ПРОВЕРКА АЭРОЭКСПРЕССА В ДОМОДЕДОВО
        if "Домодедово" in r["destination"] or "Домодедово" in r["origin"]:
            num_str = str(r["train_number"]).strip()
            if num_str.startswith("7"):
                train_type = "aeroexpress"
            else:
                # Если номер не на 7 (например, 6ХХХ), значит это обычная электричка,
                # даже если Яндекс ошибочно поставил ей тип aeroexpress
                train_type = "local" if train_type == "aeroexpress" else train_type

        # 3. Для остальных поездов проверяем наличие Москвы в маршруте
        if "Москва" in r["destination"]:
            direction = "to_moscow"
        elif "Москва" in r["origin"]:
            direction = "from_moscow"

        dep_iso = _combine_today_msk(r["departure"])
        dep_time = dep_iso[11:16] if len(dep_iso) >= 16 else ""
        mins = max(0, int(round(r["minutes"])))
        origin_short = _short(r["origin"])
        dest_short = _short(r["destination"])

        item = {
            # Поля для ScheduleBlock.tsx в мобильном приложении:
            "trip_id": r["thread_uid"],
            "train_number": r["train_number"],
            "train_type": train_type,
            "route_name": f"{origin_short} — {dest_short}",
            "departure_iso": dep_iso,
            "departure_time": dep_time,
            "minutes_until": mins,
            "platform_number": platform_num,
            "track_number": track_num,
            # Совместимость с остальными модулями:
            "thread_uid": r["thread_uid"],
            "origin": origin_short,
            "destination": dest_short,
            "departure": dep_iso,
            "minutes": mins,
            "platform": platform_num,
            "track": track_num,
        }

        if direction == "to_moscow":
            if len(to_moscow) < limit:
                to_moscow.append(item)
        else:
            if len(from_moscow) < limit:
                from_moscow.append(item)

        if len(to_moscow) >= limit and len(from_moscow) >= limit:
            break

    return {
        "station_id": station_id,
        "to_moscow": to_moscow,
        "from_moscow": from_moscow,
    }



def _combine_today_msk(t) -> str:
    today = datetime.now(MSK).date()
    dt = datetime.combine(today, t, tzinfo=MSK)
    return dt.isoformat()