"""Запросы к таблице schedules."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from ..db.pool import get_pool
from ..core.network import _STATIONS

# Московское время
MSK = timezone(timedelta(hours=3))

# --- Словари для умного определения направлений и МЦД ---
# --- Словари для умного определения направлений и МЦД ---
STATION_NAME_TO_ID = {name.lower().strip(): sid for sid, name in _STATIONS}

def _match_station_id(name: str) -> str:
    """Находит ID станции по ее названию (для парсинга origin/destination)."""
    if not name:
        return ""
    clean = re.sub(r"\s*\([^)]*\)", "", name).lower().strip()
    if clean in STATION_NAME_TO_ID:
        return STATION_NAME_TO_ID[clean]
    if name.lower().strip() in STATION_NAME_TO_ID:
        return STATION_NAME_TO_ID[name.lower().strip()]

    for vokzal, sid in [
        ("белорус", "m_bel"), ("савёл", "m_sav"), ("савел", "m_sav"), ("курск", "m_kursk"),
        ("рижск", "m_riga"), ("ленинград", "m_len"), ("казан", "m_kaz"),
        ("киев", "m_kiev"), ("ярослав", "m_yar"), ("павелец", "m_pav"),
    ]:
        if vokzal in clean:
            return sid
    return ""


# Деление станций диаметров на две стороны (A - до Москвы, B - после Москвы)
# Включает дальние станции за границами МЦД для сквозных электричек (Серпухов, Чехов, Волоколамск и т.д.)
MCD_SIDES = {
    "mcd1": {
        "A": {
            "lobnya", "sheremetyevskaya", "hlebnikovo", "vodniki", "dolgoprudnaya",
            "novodachnaya", "mark", "lianozovo", "beskudnikovo", "degunino",
            "okruzhnaya", "timiryazevskaya", "m_sav",
            "depo_sav", "lugovaya", "nekrasovskaya", "katuar", "iksha",
            "yakhroma", "dmitrov", "taldom", "dubna", "bolshaya_volga", "savyolovo",
        },
        "B": {
            "m_bel", "begovaya", "testovskaya", "fili", "slavyansky_bulvar",
            "kuntsevskaya", "rabochiy_poselok", "setun", "nemchinovka", "skolkovo",
            "bakovka", "odintsovo",
            "perkhushkovo", "zdravnitsa", "golitsyno", "zvenigorod", "kubinka1",
            "tuchkovo", "dorokhovo", "mozhaysk", "borodino",
        },
    },
    "mcd2": {
        "A": {
            "nahabino", "anikeevka", "opalikha", "krasnogorskaya", "pavshino",
            "penyagino", "volokolamskaya", "trikotazhnaya", "tushinskaya",
            "shchukinskaya", "streshnevo", "krasny_balties", "grazhdanskaya",
            "dmitrovskaya", "marya_roshcha", "rizhskaya",
            "malinovka", "dedovsk", "miitovskaya", "snegiri", "manikhino1",
            "troitskaya", "istra", "novoiyerusalimskaya", "chekhovskaya",
            "kholshcheviki", "rumyantsevo", "novopetrovskaya", "volokolamsk",
        },
        "B": {
            "ploshchad_trekh_vokzalov", "m_kursk", "moskva_tovarnaya", "kalitniki",
            "novokhokhlovskaya", "tekstilshchiki", "pechatniki", "lyublino",
            "depo_kursk", "pererva", "kuryanovo", "moskvorechye", "tsaritsyno",
            "pokrovskoe", "krasny_stroitel", "bittsa", "butovo", "shcherbinka",
            "ostafyevo", "silikatnaya", "podolsk",
            "kutuzovskaya", "vesennaya", "grivno", "lvovskaya", "kolkhoznaya",
            "stolbovaya", "sandarovo", "chepelevo", "chekhov", "luch",
            "sharakhova_okhota", "avantgard", "serpukhov", "oka", "tula",
        },
    },
    "mcd3": {
        "A": {
            "zelenograd_krukovo", "malino", "firsanovskaya", "shodnya", "podrezkovo",
            "novopodrezkovo", "molzhaninovo", "himki", "levoberezhnaya", "hovrino",
            "grachyovskaya", "mosselsmash", "likhobory", "petrovsko_razumovskaya",
            "ostankino", "mitkovo",
            "alabushevo", "radishchevo", "povarovka", "povarovo1", "berezki_dachnye",
            "podsolnechnaya", "senez", "klin", "konakovo", "tver",
        },
        "B": {
            "elektrozavodskaya", "sortirovochnaya", "aviamotornaya", "andronovka",
            "perovo", "plyushchevo", "veshnyaki", "vykhino", "kosino", "ukhtomskaya",
            "lyubertsy1", "panki", "tomilino", "kraskovo", "malakhovka", "udelnaya",
            "bykovo", "ilyinskaya", "otdykh", "kratovo", "eseninskaya", "fabrichnaya",
            "ramenskoye", "ippodrom",
            "sovkhoz", "zagornovo", "bronitsy", "raduga", "km63", "beloozerskaya",
            "faustovo", "zolotovo", "vinogradovo", "konobeevo", "trofimovo",
            "km88", "voskresensk", "shifernaya", "moskvoretskaya", "tsvetmetallurg",
            "peski", "khoroshevo", "kolomna", "golutvin", "lukhovitsy", "ryazan1",
        },
    },
    "mcd4": {
        "A": {
            "aprelevka", "pobeda", "krekshino", "sanino", "kokoshkino",
            "tolstopaltsevo", "lesnoy_gorodok", "vnukovo", "michurinets",
            "peredelkino", "solnechnaya", "meshcherskaya", "ochakovo", "aminievskaya",
            "matveevskaya", "minskaya", "poklonnaya", "kutuzovskaya_4",
            "testovskaya", "m_bel", "m_sav",
            "dachnaya", "aladino", "selyatino", "rassudovo", "ozhigovo",
            "bekasovo1", "zogino", "nara", "latyshskaya", "bashkino",
            "vorsino", "balabanovo", "obninskoye", "shemyakino", "maloyaroslavets",
            "kaluga1",
        },
        "B": {
            "marya_roshcha", "ploshchad_trekh_vokzalov", "m_kursk", "moskva_tovarnaya",
            "nizhegorodskaya", "chukhlinka", "kuskovo", "novogireevo", "reutov",
            "nikolskoe", "saltykovskaya", "kuchino", "olgino", "zheleznodorozhnaya",
            "chernoe", "zarya", "kupavna", "km33", "elektrougli", "km43",
            "khrapunovo", "esino", "fryazevo", "metallurg", "elektrostal",
            "mashinostroitel", "noginsk", "zakharovo", "pavlovsky_posad",
            "kovrigino", "drezna", "kabanovo", "orekhovo_zuevo", "krutoe", "petushki",
        },
    },
}

# Строгие конечные для определения цвета бейджа МЦД (не дальний пригород)
MCD_TERMINALS = {
    frozenset(("lobnya", "odintsovo")): "mcd1",
    frozenset(("nahabino", "podolsk")): "mcd2",
    frozenset(("zelenograd_krukovo", "ippodrom")): "mcd3",
    frozenset(("zelenograd_krukovo", "ramenskoye")): "mcd3",
    frozenset(("aprelevka", "zheleznodorozhnaya")): "mcd4",
}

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
            station_id, now_time, weekday_bit, limit * 15,
        )

    if not rows:
        async with pool.acquire() as conn:
            exists = await conn.fetchval("SELECT 1 FROM schedules WHERE station_id = $1 LIMIT 1", station_id)
        if not exists:
            return None
        return {"station_id": station_id, "to_moscow": [], "from_moscow": []}

    to_moscow: list[dict] = []
    from_moscow: list[dict] = []
    seen_trips: set[tuple] = set()

    for r in rows:
        dep_iso = _combine_today_msk(r["departure"])
        dep_time = dep_iso[11:16] if len(dep_iso) >= 16 else ""

        # --- ДЕДУПЛИКАЦИЯ РЕЙСОВ ---
        dedup_key = (str(r["train_number"] or r["thread_uid"]).strip(), dep_time)
        if dedup_key in seen_trips:
            continue
        seen_trips.add(dedup_key)

        platform_num, track_num = _parse_platform(r["platform"])

        # --- УМНАЯ ЛОГИКА ОПРЕДЕЛЕНИЯ ТИПА И НАПРАВЛЕНИЯ ---
        o_id = _match_station_id(r["origin"])
        d_id = _match_station_id(r["destination"])

        train_type = r["train_type"]
        direction = r["direction"]

        # 1. Цвет бейджа МЦД по точным конечным
        if frozenset((o_id, d_id)) in MCD_TERMINALS:
            train_type = "mcd"

        # 2. Направление для всех сквозных поездов (в т.ч. Серпухов - Нахабино, Чехов - Волоколамск)
        for sides in MCD_SIDES.values():
            if o_id in sides["A"] and d_id in sides["B"]:
                direction = "to_moscow" if station_id in sides["A"] else "from_moscow"
                break
            elif o_id in sides["B"] and d_id in sides["A"]:
                direction = "to_moscow" if station_id in sides["B"] else "from_moscow"
                break

        # 3. ЖЕСТКАЯ ПРОВЕРКА АЭРОЭКСПРЕССА В ДОМОДЕДОВО
        if "Домодедово" in r["destination"] or "Домодедово" in r["origin"]:
            num_str = str(r["train_number"]).strip()
            if num_str.startswith("7"):
                train_type = "aeroexpress"
            else:
                train_type = "local" if train_type == "aeroexpress" else train_type

        # 4. Для остальных поездов проверяем наличие Москвы в маршруте
        if "Москва" in r["destination"]:
            direction = "to_moscow"
        elif "Москва" in r["origin"]:
            direction = "from_moscow"

        mins = max(0, int(round(r["minutes"])))
        origin_short = _short(r["origin"])
        dest_short = _short(r["destination"])

        item = {
            "trip_id": r["thread_uid"],
            "train_number": r["train_number"],
            "train_type": train_type,
            "route_name": f"{origin_short} — {dest_short}",
            "departure_iso": dep_iso,
            "departure_time": dep_time,
            "minutes_until": mins,
            "platform_number": platform_num,
            "track_number": track_num,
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