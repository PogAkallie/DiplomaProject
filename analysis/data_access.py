"""
data_access.py
Слой за достъп до данните на аналитичната част на системата.

Архитектурен контекст:
Анализът е обособен като самостоятелен слой, огледален на обработващия
поток (scraper → cleaner → validator → loader → БД). Потокът тук е:

    products.db → data_access → transform → charts → фигури

Този модул е ЕДИНСТВЕНОТО място в аналитичния слой, където се пишат
SQL заявки и изобщо се четат входни данни. Тук се зареждат и
официалните данни на НСИ, с които онлайн индексът се сравнява
(load_official_inflation). Всички останали аналитични модули работят
с pandas DataFrame, върнат оттук, и не знаят нищо за схемата на
базата или за формата на файловете.
Разделението повтаря принципа от loader.py: една отговорност на
модул, така че схемата да може да се променя, без да засяга
трансформациите и визуализациите.

Ключови проектни решения:
  1. Достъпът е САМО за четене — модулът никога не пише в базата.
     Отварянето става в изричен read-only режим (URI mode=ro), така че
     аналитичен код по погрешка не може да замърси събраните данни.
  2. Методологични филтри на входа:
       - записите с extraction_level='heuristic' се изключват по
         подразбиране (най-ненадеждното ниво; резервен механизъм на
         tmarket_scraper.py) — анализът стъпва само на надеждни данни;
       - хронологичните анализи ползват price_regular; price_discount
         се връща отделно, за да служи на самостоятелния анализ на
         промоционалното поведение, но НИКОГА не се смесва с
         редовната цена в един ред (смесването би отразило
         промоционалния календар, а не инфлация).
  3. scraped_at се съхранява като ISO 8601 текст в UTC (вж. loader.py)
     — тук се преобразува еднократно в datetime, така че надолу по
     веригата всички модули работят с готови времеви типове.
  4. db_path е параметър с подразбиране DB_NAME от database.py —
     същият файл, същата логика за местоположение. Параметърът
     позволява тестове върху отделна контролна база, без monkey-patch.
"""

import logging
import sqlite3
from pathlib import Path

import pandas as pd

# database/ е съседен пакет спрямо analysis/ — добавяме корена на
# проекта в пътя за търсене, за да работи стартиране и от корена,
# и от самата директория analysis/.
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from database.database import DB_NAME  # noqa: E402


log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Връзка само за четене
# ---------------------------------------------------------------------------

def get_readonly_connection(db_path: str | None = None) -> sqlite3.Connection:
    """
    Отваря връзка към базата в режим само за четене.

    За разлика от database.get_connection (използвана от записващия
    поток), тук връзката се отваря чрез URI с mode=ro. SQLite отказва
    всякакъв запис през такава връзка, което прави невъзможно
    аналитичен код да промени или изтрие събрани наблюдения дори при
    програмна грешка. Липсващ файл също предизвиква незабавна грешка,
    вместо SQLite тихо да създаде нова празна база — същият принцип
    на явния провал, приложен в ebag_scraper.py.
    """
    path = Path(db_path or DB_NAME).resolve()
    if not path.exists():
        raise FileNotFoundError(
            f"Базата данни не е намерена: {path}. "
            "Анализът изисква вече събрани данни (products.db)."
        )
    uri = f"file:{path.as_posix()}?mode=ro"
    return sqlite3.connect(uri, uri=True)


# ---------------------------------------------------------------------------
# Основно четене на ценовите наблюдения
# ---------------------------------------------------------------------------

# Една заявка, една отговорност: свързва наблюденията с описателните
# данни на продуктите и връща "дълга" (tidy) таблица — по един ред на
# ценово наблюдение. Всички агрегации са работа на transform.py.
_BASE_QUERY = """
    SELECT
        ph.product_id,
        p.name,
        p.category,
        p.source_site,
        ph.price_regular,
        ph.price_discount,
        ph.currency,
        ph.extraction_level,
        ph.scraped_at
    FROM price_history AS ph
    JOIN products AS p ON p.id = ph.product_id
"""


def load_price_observations(
    db_path: str | None = None,
    sources: list[str] | None = None,
    include_heuristic: bool = False,
) -> pd.DataFrame:
    """
    Зарежда ценовите наблюдения като pandas DataFrame.

    Параметри:
      db_path            път до базата; по подразбиране products.db
                         в корена на проекта (DB_NAME от database.py)
      sources            списък от източници за филтриране, напр.
                         ["lidl", "ebag"]; None или празен списък
                         връща всички източници
      include_heuristic  False (по подразбиране) изключва записите с
                         extraction_level='heuristic' — резервното и
                         най-ненадеждно ниво на извличане. True ги
                         включва, напр. за анализ на самото качество
                         на данните.

    Връща DataFrame с колони:
      product_id, name, category, source_site, price_regular,
      price_discount, currency, extraction_level,
      scraped_at (datetime, UTC), scraped_date (date),
      is_promo (bool — налична промоционална цена за наблюдението)

    Филтрите се прилагат на ниво SQL с параметризирани заявки, така че
    в паметта изобщо не се зареждат редове, които методологията
    изключва.
    """
    conditions: list[str] = []
    params: list[str] = []

    if not include_heuristic:
        conditions.append("ph.extraction_level != ?")
        params.append("heuristic")

    # Празният списък съзнателно се третира като None: заявка без
    # нито един източник няма смислена употреба, затова и в двата
    # случая се връщат всички източници (документирано решение).
    if sources:
        placeholders = ", ".join("?" for _ in sources)
        conditions.append(f"p.source_site IN ({placeholders})")
        params.extend(sources)

    query = _BASE_QUERY
    if conditions:
        query += " WHERE " + " AND ".join(conditions)
    query += " ORDER BY ph.scraped_at"

    conn = get_readonly_connection(db_path)
    try:
        df = pd.read_sql_query(query, conn, params=params)
    finally:
        conn.close()

    # Еднократно преобразуване на времето: ISO 8601 текст → datetime в
    # UTC. Всички следващи модули получават готови времеви типове и не
    # се занимават с формата на съхранение.
    df["scraped_at"] = pd.to_datetime(df["scraped_at"], utc=True, format="ISO8601")
    df["scraped_date"] = df["scraped_at"].dt.date

    # Наличието на промоция е свойство на наблюдението, изведено от
    # схемата: loader-ът записва price_discount само при действителна
    # промоция (вж. семантиката price_eur / current_price_eur).
    df["is_promo"] = df["price_discount"].notna()

    log.info(
        "Заредени %d ценови наблюдения за %d продукта от %d източника "
        "(heuristic: %s).",
        len(df),
        df["product_id"].nunique(),
        df["source_site"].nunique(),
        "включен" if include_heuristic else "изключен",
    )
    return df


# ---------------------------------------------------------------------------
# Обзор на набора от данни
# ---------------------------------------------------------------------------

def dataset_overview(db_path: str | None = None) -> pd.DataFrame:
    """
    Връща обзорна таблица на набора от данни по източник.

    За всеки source_site: брой продукти, брой ценови наблюдения,
    първа и последна дата на събиране, брой отделни дни на събиране и
    брой наблюдения по ниво на извличане. Обзорът чете ВСИЧКИ записи
    (включително heuristic), защото предназначението му е да опише
    набора такъв, какъвто е — включително за раздела за качество и
    надеждност на данните в дипломната работа.
    """
    query = """
        SELECT
            p.source_site,
            COUNT(DISTINCT ph.product_id)      AS products,
            COUNT(*)                           AS observations,
            MIN(date(ph.scraped_at))           AS first_date,
            MAX(date(ph.scraped_at))           AS last_date,
            COUNT(DISTINCT date(ph.scraped_at)) AS distinct_days,
            SUM(CASE WHEN ph.extraction_level = 'api'       THEN 1 ELSE 0 END) AS level_api,
            SUM(CASE WHEN ph.extraction_level = 'json'      THEN 1 ELSE 0 END) AS level_json,
            SUM(CASE WHEN ph.extraction_level = 'dom'       THEN 1 ELSE 0 END) AS level_dom,
            SUM(CASE WHEN ph.extraction_level = 'heuristic' THEN 1 ELSE 0 END) AS level_heuristic
        FROM price_history AS ph
        JOIN products AS p ON p.id = ph.product_id
        GROUP BY p.source_site
        ORDER BY p.source_site
    """
    conn = get_readonly_connection(db_path)
    try:
        df = pd.read_sql_query(query, conn)
    finally:
        conn.close()

    log.info("Обзор: %d източника, общо %d наблюдения.",
             len(df), int(df["observations"].sum()) if len(df) else 0)
    return df


# ---------------------------------------------------------------------------
# Официална статистика за сравнение
# ---------------------------------------------------------------------------
# Методологичен контекст: за да се прецени дали онлайн индексът следва
# инфлацията на храните, той се съпоставя с официалния индекс на
# потребителските цени (ИПЦ) и хармонизирания индекс (ХИПЦ) на НСИ.
# Официалните стойности не се извличат автоматично, а се пренасят на
# ръка от месечните прессъобщения „Инфлация и индекси на
# потребителските цени“ във файла reference/nsi_food_inflation.csv.
# Причината е, че те се публикуват веднъж месечно като документ, а не
# като програмен интерфейс, и всяка стойност трябва да може да бъде
# проследена до конкретно прессъобщение. Затова всеки ред на файла
# носи и адреса на източника си, както и дали данните са окончателни
# или експресна оценка.

REFERENCE_DIR = Path(__file__).resolve().parent / "reference"
OFFICIAL_INFLATION_CSV = REFERENCE_DIR / "nsi_food_inflation.csv"
OFFICIAL_COLUMNS = [
    "cpi_food_mom", "hicp_food_mom",     # храни и безалкохолни напитки, спрямо предходния месец
    "cpi_food_yoy", "hicp_food_yoy",     # същата група, спрямо същия месец на предходната година
    "cpi_all_mom", "hicp_all_mom",       # общ индекс, спрямо предходния месец
    "cpi_all_yoy", "hicp_all_yoy",       # общ индекс, спрямо същия месец на предходната година
]


def load_official_inflation(path: str | Path | None = None) -> pd.DataFrame:
    """
    Зарежда официалните месечни изменения на цените от НСИ.

    Параметри:
      path  път до файла; по подразбиране reference/nsi_food_inflation.csv
            до този модул

    Връща DataFrame, индексиран по месец във вида „ГГГГ-ММ“, с числовите
    колони от OFFICIAL_COLUMNS в проценти и с текстовите колони release
    (окончателни данни или експресна оценка) и source (адрес на
    прессъобщението).

    Файлът е с разделител точка и запетая и с десетична запетая, като
    таблиците, които аналитичният слой записва, поради което се отваря
    и попълва направо в Excel. Липсващ файл, липсваща колона, неправилен
    запис на месеца или повторен месец предизвикват явна грешка, за да
    не участва в сравнението стойност, чийто произход не е ясен.
    """
    path = Path(path or OFFICIAL_INFLATION_CSV)
    if not path.exists():
        raise FileNotFoundError(
            f"Файлът с официалните данни не е намерен: {path}."
        )
    df = pd.read_csv(path, sep=";", decimal=",", encoding="utf-8-sig",
                     dtype={"month": str})

    missing = sorted({"month", "release", "source", *OFFICIAL_COLUMNS} - set(df.columns))
    if missing:
        raise ValueError(f"Липсващи колони в {path.name}: {', '.join(missing)}.")
    if not df["month"].fillna("").str.fullmatch(r"\d{4}-(0[1-9]|1[0-2])").all():
        raise ValueError(f"Месецът в {path.name} трябва да е във вида ГГГГ-ММ.")
    if df["month"].duplicated().any():
        raise ValueError(f"Повторен месец в {path.name}.")

    df[OFFICIAL_COLUMNS] = df[OFFICIAL_COLUMNS].astype(float)
    df = df.set_index("month").sort_index()
    log.info("Официални данни: %d месеца (%s – %s).",
             len(df), df.index.min(), df.index.max())
    return df


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
    )
    print("=== Обзор на набора от данни ===")
    print(dataset_overview().to_string(index=False))
    print()
    df = load_price_observations()
    print("=== Първи 5 наблюдения (без heuristic) ===")
    print(df.head().to_string(index=False))