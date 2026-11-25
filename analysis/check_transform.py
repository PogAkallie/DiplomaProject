"""
check_transform.py
Проверочен скрипт за analysis/transform.py.

Първата част проверява трансформациите върху ръчно построени данни с
предвидими гранични случаи:
  - две наблюдения за един продукт в ЕДНА седмица (различни дни) - 
    трябва да остане последното по време;
  - наблюдение без редовна цена - трябва да се изключи с журнално
    предупреждение;
  - пропусната седмица - трябва да остане празнина (NaN в матрицата),
    а не да се запълва;
  - наблюдение в неделя и наблюдение в понеделник - трябва да попаднат
    в РАЗЛИЧНИ ISO седмици;
  - преименуван продукт - метаданните трябва да носят последното име.

Втората част е цялостна: контролната база от check_data_access се
прекарва през data_access → transform, за да се потвърди, че двата
модула си подават данните безпроблемно.

Стартиране от корена на проекта:
    python analysis/check_transform.py
"""

import sys
import tempfile
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from analysis import data_access, transform
from analysis.check_data_access import build_control_db


CHECKS: list[tuple[str, bool]] = []


def check(name: str, condition: bool) -> None:
    CHECKS.append((name, condition))
    print(f"  {'OK ' if condition else 'FAIL'}  {name}")


def ts(y, m, d, hour=3):
    return pd.Timestamp(datetime(y, m, d, hour, tzinfo=timezone.utc))


def build_edge_case_frame() -> pd.DataFrame:
    """Ръчно построени наблюдения с граничните случаи от заглавието."""
    rows = [
        # product 1: две наблюдения в СЪЩАТА ISO седмица (пон. 2 март и
        # четв. 5 март 2026) - да остане второто (2.30)
        dict(product_id=1, name="Мляко", category="Млечни",
             source_site="lidl", price_regular=2.20, price_discount=None,
             currency="EUR", extraction_level="json",
             scraped_at=ts(2026, 3, 2)),
        dict(product_id=1, name="Мляко", category="Млечни",
             source_site="lidl", price_regular=2.30, price_discount=None,
             currency="EUR", extraction_level="json",
             scraped_at=ts(2026, 3, 5)),
        # product 1: пропусната седмица (9–15 март няма), после 16 март
        dict(product_id=1, name="Мляко", category="Млечни",
             source_site="lidl", price_regular=2.35, price_discount=None,
             currency="EUR", extraction_level="json",
             scraped_at=ts(2026, 3, 16)),
        # product 2: наблюдение БЕЗ редовна цена (само промоционална) -
        # валидаторът допуска такъв запис, редовата серия го изключва
        dict(product_id=2, name="Кафе", category="Кафе",
             source_site="ebag", price_regular=None, price_discount=4.99,
             currency="EUR", extraction_level="api",
             scraped_at=ts(2026, 3, 2)),
        dict(product_id=2, name="Кафе", category="Кафе",
             source_site="ebag", price_regular=5.49, price_discount=None,
             currency="EUR", extraction_level="api",
             scraped_at=ts(2026, 3, 9)),
        # product 3: неделя 8 март и понеделник 9 март - РАЗЛИЧНИ ISO
        # седмици (2 март и 9 март)
        dict(product_id=3, name="Яйца M", category="Млечни",
             source_site="ebag", price_regular=3.20, price_discount=None,
             currency="EUR", extraction_level="api",
             scraped_at=ts(2026, 3, 8)),
        dict(product_id=3, name="Яйца L", category="Млечни",
             source_site="ebag", price_regular=3.40, price_discount=None,
             currency="EUR", extraction_level="api",
             scraped_at=ts(2026, 3, 9)),
    ]
    df = pd.DataFrame(rows)
    df["is_promo"] = df["price_discount"].notna()
    df["scraped_date"] = df["scraped_at"].dt.date
    return df


def main() -> int:
    df = build_edge_case_frame()

    print("Проверка 1: седмична решетка (assign_week)")
    wk = transform.assign_week(df)
    check("входният DataFrame не е променен", "week" not in df.columns)
    check("2 и 5 март попадат в седмицата от понеделник 2 март",
          set(wk.loc[wk["product_id"] == 1, "week"].iloc[:2]) == {date(2026, 3, 2)})
    check("неделя 8 март е в седмицата от 2 март",
          wk.loc[(wk["product_id"] == 3)
                 & (wk["scraped_date"] == date(2026, 3, 8)), "week"].iloc[0]
          == date(2026, 3, 2))
    check("понеделник 9 март започва НОВА седмица (9 март)",
          wk.loc[(wk["product_id"] == 3)
                 & (wk["scraped_date"] == date(2026, 3, 9)), "week"].iloc[0]
          == date(2026, 3, 9))

    print("Проверка 2: една редовна цена на продукт на седмица")
    weekly = transform.weekly_regular_prices(df)
    p1w1 = weekly.loc[(weekly["product_id"] == 1)
                      & (weekly["week"] == date(2026, 3, 2))]
    check("при две наблюдения в седмица остава последното (2.30)",
          len(p1w1) == 1 and p1w1["price_regular"].iloc[0] == 2.30)
    check("наблюдението без редовна цена е изключено",
          len(weekly.loc[(weekly["product_id"] == 2)
                         & (weekly["week"] == date(2026, 3, 2))]) == 0)
    check("останалите наблюдения на същия продукт са запазени",
          len(weekly.loc[weekly["product_id"] == 2]) == 1)
    check("общо 5 стойности (7 реда − 1 без цена − 1 слят в седмица)",
          len(weekly) == 7 - 1 - 1)

    print("Проверка 3: широка матрица и празнини")
    matrix = transform.weekly_price_matrix(weekly)
    check("матрицата е седмици × продукти",
          list(matrix.columns) == [1, 2, 3])
    check("пропуснатата седмица на продукт 1 е NaN, не запълнена",
          pd.isna(matrix.loc[date(2026, 3, 9), 1]))
    check("седмиците са в хронологичен ред",
          list(matrix.index) == sorted(matrix.index))

    print("Проверка 4: метаданни на продуктите")
    meta = transform.product_metadata(df)
    check("по един ред на продукт", len(meta) == 3)
    check("преименуваният продукт носи последното име ('Яйца L')",
          meta.loc[3, "name"] == "Яйца L")

    print("Проверка 5: цялостно - контролна база → data_access → transform")
    tmp_dir = tempfile.mkdtemp(prefix="check_transform_")
    control_db = str(Path(tmp_dir) / "control.db")
    build_control_db(control_db)
    obs = data_access.load_price_observations(control_db)
    weekly_db = transform.weekly_regular_prices(obs)
    matrix_db = transform.weekly_price_matrix(weekly_db)
    # Контролната база: 5 продукта без heuristic; lidl/ebag по 8 седмици,
    # tmarket (продукт 5) 4 седмици; по едно наблюдение на седмица.
    check("матрицата е 8 седмици × 5 продукта",
          matrix_db.shape == (8, 5))
    check("нито една стойност не е загубена при по 1 наблюдение/седмица",
          int(matrix_db.notna().sum().sum()) == len(obs))
    check("прекъснатата история на tmarket дава точно 4 празни седмици",
          int(matrix_db[5].isna().sum()) == 4)
    check("поскъпването на млякото е монотонно в матрицата",
          matrix_db[1].dropna().is_monotonic_increasing)

    failed = [name for name, ok in CHECKS if not ok]
    print(f"\nРезултат: {len(CHECKS) - len(failed)}/{len(CHECKS)} успешни проверки.")
    if failed:
        print("Неуспешни: " + "; ".join(failed))
        return 1
    return 0


if __name__ == "__main__":
    import logging
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s [%(levelname)s] %(message)s")
    sys.exit(main())