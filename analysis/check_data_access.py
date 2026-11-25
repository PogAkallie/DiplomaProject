"""
check_data_access.py
Проверочен скрипт за analysis/data_access.py.

Изгражда контролна SQLite база с ТОЧНАТА схема на проекта (чрез
оригиналната create_tables от database/database.py, пренасочена към
временен файл) и я попълва с контролни данни, повтарящи реалната
структура: lidl (json), ebag (api), tmarket (dom + heuristic),
седмични наблюдения, промоции и прекъсната история за tmarket.

Проверява:
  1. Връзката е строго само за четене (запис през нея се проваля).
  2. Липсваща база предизвиква явна грешка, а не тиха празна база.
  3. Записите с ниво 'heuristic' се изключват по подразбиране и се
     включват само при изрично поискване.
  4. Филтърът по източници работи коректно.
  5. scraped_at се преобразува в datetime (UTC), scraped_date и
     is_promo се извеждат правилно.
  6. dataset_overview връща верни бройки по източник и ниво.

Стартиране от корена на проекта:
    python analysis/check_data_access.py
"""

import sqlite3
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from database import database as db_module
from analysis import data_access


CHECKS: list[tuple[str, bool]] = []


def check(name: str, condition: bool) -> None:
    CHECKS.append((name, condition))
    print(f"  {'OK ' if condition else 'FAIL'}  {name}")


def build_control_db(path: str) -> None:
    """Създава контролна база с реалната схема и контролни данни."""
    # Пренасочваме DB_NAME еднократно, за да използваме оригиналната
    # create_tables - така схемата на контролната база е гарантирано
    # идентична с продукционната, без копиране на SQL.
    original = db_module.DB_NAME
    db_module.DB_NAME = path
    try:
        db_module.create_tables()
    finally:
        db_module.DB_NAME = original

    conn = sqlite3.connect(path)
    cur = conn.cursor()

    products = [
        # (name, category, product_url, source_site)
        ("Прясно мляко 3% 1л", "Млечни продукти", "https://www.lidl.bg/p/mliako/p1", "lidl"),
        ("Кафе мляно 250г",    "Кафе и чай",      "https://www.lidl.bg/p/kafe/p2",   "lidl"),
        ("Яйца M 10 бр.",      "Млечни продукти", "https://www.ebag.bg/products/101", "ebag"),
        ("Олио 1л",            "Основни храни",   "https://www.ebag.bg/products/102", "ebag"),
        ("Хляб бял 650г",      "Хлебни изделия",  "https://tmarketonline.bg/product/hlyab", "tmarket"),
        ("Захар 1кг",          "Основни храни",   "https://tmarketonline.bg/product/zahar", "tmarket"),
    ]
    cur.executemany(
        "INSERT INTO products (name, category, product_url, source_site) VALUES (?, ?, ?, ?)",
        products,
    )

    # 8 седмични наблюдения, започващи от 1 февруари 2026 (UTC),
    # по подобие на реалния седмичен ритъм на GitHub Actions.
    start = datetime(2026, 2, 1, 3, 0, tzinfo=timezone.utc)
    rows = []
    for week in range(8):
        ts = (start + timedelta(weeks=week)).isoformat()
        # lidl - ниво json; млякото поскъпва, кафето е с промоция в
        # седмици 2 и 3
        rows.append((1, 2.10 + 0.05 * week, None, "EUR", "json", ts))
        promo = 4.99 if week in (2, 3) else None
        rows.append((2, 5.49, promo, "EUR", "json", ts))
        # ebag - ниво api
        rows.append((3, 3.20 + 0.02 * week, None, "EUR", "api", ts))
        rows.append((4, 3.80, 3.50 if week == 5 else None, "EUR", "api", ts))
        # tmarket - прекъсната история: данни само до седмица 3 вкл.,
        # хлябът е dom, захарта е heuristic (за проверка на филтъра)
        if week <= 3:
            rows.append((5, 1.45 + 0.03 * week, None, "EUR", "dom", ts))
            rows.append((6, 1.99, None, "EUR", "heuristic", ts))

    cur.executemany(
        """INSERT INTO price_history
           (product_id, price_regular, price_discount, currency,
            extraction_level, scraped_at)
           VALUES (?, ?, ?, ?, ?, ?)""",
        rows,
    )
    conn.commit()
    conn.close()


def main() -> int:
    tmp_dir = tempfile.mkdtemp(prefix="check_data_access_")
    control_db = str(Path(tmp_dir) / "control.db")
    build_control_db(control_db)
    print(f"Контролна база: {control_db}\n")

    # 1. Връзката е само за четене
    print("Проверка 1: режим само за четене")
    conn = data_access.get_readonly_connection(control_db)
    write_refused = False
    try:
        conn.execute("DELETE FROM price_history")
    except sqlite3.OperationalError:
        write_refused = True
    finally:
        conn.close()
    check("запис през аналитичната връзка се отказва", write_refused)

    # 2. Липсваща база — явна грешка
    print("Проверка 2: явен провал при липсваща база")
    missing_raises = False
    try:
        data_access.get_readonly_connection(str(Path(tmp_dir) / "nyama.db"))
    except FileNotFoundError:
        missing_raises = True
    check("липсващ файл предизвиква FileNotFoundError", missing_raises)

    # 3. Филтър по ниво на извличане
    print("Проверка 3: изключване на ниво 'heuristic'")
    df = data_access.load_price_observations(control_db)
    df_all = data_access.load_price_observations(control_db, include_heuristic=True)
    check("по подразбиране няма записи с ниво 'heuristic'",
          "heuristic" not in set(df["extraction_level"]))
    check("продуктът, извлечен само евристично, липсва изцяло",
          6 not in set(df["product_id"]))
    check("include_heuristic=True връща и четирите heuristic записа",
          (df_all["extraction_level"] == "heuristic").sum() == 4)
    check("разликата в броя редове е точно 4",
          len(df_all) - len(df) == 4)

    # 4. Филтър по източници
    print("Проверка 4: филтър по източници")
    df_two = data_access.load_price_observations(control_db, sources=["lidl", "ebag"])
    check("връщат се само поисканите източници",
          set(df_two["source_site"]) == {"lidl", "ebag"})
    check("lidl и ebag имат по 16 наблюдения (2 продукта × 8 седмици)",
          df_two.groupby("source_site").size().to_dict()
          == {"ebag": 16, "lidl": 16})

    # 5. Времеви типове и извлечени колони
    print("Проверка 5: времеви типове и извлечени колони")
    # Не сравняваме точния низ на типа, защото различните версии на
    # pandas ползват различна вътрешна разделителност (ns/us).
    # Същественото свойство е: времеви тип с часова зона UTC.
    dtype = df["scraped_at"].dtype
    import pandas as pd
    check("scraped_at е datetime с часова зона UTC",
          isinstance(dtype, pd.DatetimeTZDtype) and str(dtype.tz) == "UTC")
    check("scraped_date съвпада с датата на scraped_at",
          (df["scraped_date"] == df["scraped_at"].dt.date).all())
    check("is_promo следва наличието на price_discount",
          (df["is_promo"] == df["price_discount"].notna()).all())
    check("промоциите са точно 3 (кафе ×2, олио ×1)",
          int(df["is_promo"].sum()) == 3)
    check("редът е хронологичен", df["scraped_at"].is_monotonic_increasing)

    # 6. Обзор на набора
    print("Проверка 6: обзор на набора от данни")
    ov = data_access.dataset_overview(control_db).set_index("source_site")
    check("обзорът съдържа и трите източника",
          set(ov.index) == {"ebag", "lidl", "tmarket"})
    check("tmarket: 2 продукта, 8 наблюдения (прекъсната история)",
          ov.loc["tmarket", "products"] == 2
          and ov.loc["tmarket", "observations"] == 8)
    check("tmarket: 4 dom + 4 heuristic",
          ov.loc["tmarket", "level_dom"] == 4
          and ov.loc["tmarket", "level_heuristic"] == 4)
    check("ebag: всички наблюдения са от ниво api",
          ov.loc["ebag", "level_api"] == ov.loc["ebag", "observations"] == 16)
    check("lidl: всички наблюдения са от ниво json",
          ov.loc["lidl", "level_json"] == ov.loc["lidl", "observations"] == 16)
    check("последната дата на tmarket е по-ранна от тази на lidl",
          ov.loc["tmarket", "last_date"] < ov.loc["lidl", "last_date"])

    print("\n=== Обзор (контролна база) ===")
    print(data_access.dataset_overview(control_db).to_string(index=False))

    failed = [name for name, ok in CHECKS if not ok]
    print(f"\nРезултат: {len(CHECKS) - len(failed)}/{len(CHECKS)} успешни проверки.")
    if failed:
        print("Неуспешни: " + "; ".join(failed))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())