"""Запросы к таблице schedules."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from ..db.pool import get_pool
from ..core.network import _STATIONS

# Московское время
MSK = timezone(timedelta(hours=3))

# --- Словари для умного определения направлений и МЦД ---
STATION_NAME_TO_ID = {name.lower().strip(): sid for sid, name in _STATIONS}

def _clean_station_name(name: str) -> str:
    if not name:
        return ""
    return re.sub(r"\s*\([^)]*\)", "", name).lower().strip()

def _match_station_id(name: str) -> str:
    """Находит ID станции по ее названию (для парсинга origin/destination)."""
    if not name:
        return ""
    clean = _clean_station_name(name)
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


# Упорядоченные линии от конца A (север/запад) через Москву ("MOSCOW") до конца B (юг/восток)
# По русским названиям в нижнем регистре — не зависит от латинских ID!
ORDERED_CORRIDORS: list[list[str]] = [
    # D1 + Савёловское и Белорусское направления
    [
        "савёлово", "савелово", "большая волга", "дубна", "талдом", "дмитров",
        "яхрома", "икша", "катуар", "некрасовская", "луговая", "депо",
        "лобня", "шереметьевская", "хлебниково", "водники", "долгопрудная",
        "новодачная", "марк", "лианозово", "бескудниково", "дегунино",
        "окружная", "тимирязевская", "савёловская", "савеловская", "m_sav",
        "MOSCOW",
        "m_bel", "белорусская", "беговая", "тестовская", "фили",
        "славянский бульвар", "кунцевская", "рабочий посёлок", "рабочий поселок",
        "сетунь", "немчиновка", "сколково", "баковка", "одинцово",
        "перхушково", "здравница", "голицыно", "звенигород", "кубинка-1",
        "кубинка 1", "тучково", "дорохово", "можайск", "бородино",
    ],
    # D2 + Рижское и Курское направления
    [
        "шаховская", "волоколамск", "новопетровская", "румянцево", "холщёвики",
        "холщевики", "чеховская", "новоиерусалимская", "истра", "троицкая",
        "манихино-1", "манихино 1", "снегири", "миитовская", "дедовск",
        "малиновка", "нахабино", "аникеевка", "опалиха", "красногорская",
        "павшино", "пенягино", "волоколамская", "трикотажная", "тушинская",
        "щукинская", "стрешнево", "красный балтиец", "гражданская",
        "дмитровская", "марьина роща", "рижская",
        "MOSCOW",
        "площадь трёх вокзалов", "площадь трех вокзалов", "каланчёвская",
        "каланчевская", "m_kursk", "курская", "москва-товарная",
        "москва товарная", "калитки", "новохохловская", "текстильщики",
        "печатники", "люблино", "депо", "перерва", "курьяново",
        "москворечье", "царицыно", "покровское", "покровская",
        "красный строитель", "битца", "бутово", "щербинка", "остафьево",
        "силикатная", "подольск", "кутузовская", "весенняя", "гривно",
        "львовская", "колхозная", "столбовая", "сандарово", "чепелёво",
        "чепелево", "чехов", "луч", "шарапова охота", "авангард",
        "серпухов", "ока", "тарусская", "тула",
    ],
    # D3 + Ленинградское и Казанское направления
    [
        "тверь", "конаково грэс", "клин", "сенеж", "подсолнечная",
        "берёзки-дачные", "березки-дачные", "поварово-1", "поварово 1",
        "поваровка", "радищево", "алабушево", "зеленоград-крюково", "крюково",
        "малино", "фирсановская", "сходня", "подрезково", "новоподрезково",
        "молжаниново", "химки", "левобережная", "ховрино", "грачёвская",
        "грачевская", "моссельмаш", "лихоборы", "петровско-разумовская",
        "останкино", "митьково",
        "MOSCOW",
        "электрозаводская", "сортировочная", "авиамоторная", "андроновка",
        "перово", "плющево", "вешняки", "выхино", "косино", "ухтомская",
        "люберцы-1", "люберцы 1", "панки", "томилино", "красково",
        "малаховка", "удельная", "быково", "ильинская", "отдых", "кратово",
        "есенинская", "фабричная", "раменское", "ипподром", "совхоз",
        "загорново", "бронницы", "радуга", "63 км", "белоозёрская",
        "белоозерская", "фаустово", "золотово", "виноградово", "конобеево",
        "трофимово", "88 км", "воскресенск", "шиферная", "москворецкая",
        "цветметаллург", "пески", "хорошёво", "хорошево", "коломна",
        "голутвин", "луховицы", "рязань-1", "рязань 1",
    ],
    # D4 + Киевское и Горьковское направления
    [
        "калуга-1", "калуга 1", "малоярославец", "шемякино", "обнинское",
        "балабаново", "ворсино", "башкино", "латышская", "нара", "зосимова пустынь",
        "бекасово-1", "бекасово 1", "ожигово", "рассудово", "селятино",
        "алабино", "дачная", "апрелевка", "победа", "крёкшино", "крекшино",
        "санино", "кокошкино", "толстопальцево", "лесной городок", "внуково",
        "мичуринец", "переделкино", "солнечная", "мещерская", "очаково",
        "аминьевская", "матвеевская", "минская", "поклонная", "кутузовская",
        "тестовская", "m_bel", "белорусская", "m_sav", "савёловская", "савеловская",
        "MOSCOW",
        "марьина роща", "площадь трёх вокзалов", "площадь трех вокзалов",
        "m_kursk", "курская", "москва-товарная", "москва товарная",
        "нижегородская", "чухлинка", "кусково", "новогиреево", "реутов",
        "никольское", "салтыковская", "кучино", "ольгино", "железнодорожная",
        "чёрное", "черное", "заря", "купавна", "33 км", "электроугли",
        "43 км", "храпуново", "есино", "фрязево", "металлург", "электросталь",
        "машиностроитель", "ногинск", "захарово", "павловский посад",
        "ковригино", "дрезна", "кабаново", "орехово-зуево", "крутое", "петушки",
    ],
]

ID_TO_STATION_NAME = {sid: name.lower().strip() for sid, name in _STATIONS}


def _resolve_corridor_direction(station_id: str, origin_raw: str, dest_raw: str) -> str | None:
    """Определяет направление ('to_moscow' / 'from_moscow') по порядку станций на линии."""
    st_name = ID_TO_STATION_NAME.get(station_id, "")
    o_name = _clean_station_name(origin_raw)
    d_name = _clean_station_name(dest_raw)
    if not st_name or not o_name or not d_name:
        return None

    for line in ORDERED_CORRIDORS:
        if st_name in line and o_name in line and d_name in line:
            i_moscow = line.index("MOSCOW")
            i_st = line.index(st_name)
            i_o = line.index(o_name)
            i_d = line.index(d_name)
            if i_o == i_d:
                return None
            if i_st < i_moscow:
                # Станция на стороне A: движение к большему индексу = к Москве
                return "to_moscow" if i_d > i_o else "from_moscow"
            else:
                # Станция на стороне B: движение к меньшему индексу = к Москве
                return "to_moscow" if i_d < i_o else "from_moscow"
    return None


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
        "Москва (Савёловский вокзал)": "Москва Сав.",
        "Москва (Ленинградский вокзал)": "Москва Лен.",
        "Тула (Московский вокзал)":    "Тула Моск.",
        "аэропорт Домодедово":          "Аэропорт Дмд.",
        "Аэропорт Домодедово":          "Аэропорт Дмд.",
        "Площадь Трёх Вокзалов":        "Площадь 3-х вкз.",
    }
    if name in replacements:
        return replacements[name]
    # Убираем длинные приписки в скобках вроде "(Курский вокзал)" или "(Московский вокзал)"
    return re.sub(r"\s*\([^)]*вокзал[^)]*\)", "", name).strip()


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

        # 2. Направление по порядку станций (работает для всех сквозных и укороченных рейсов)
        corridor_dir = _resolve_corridor_direction(station_id, r["origin"], r["destination"])
        if corridor_dir:
            direction = corridor_dir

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