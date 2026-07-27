"""
check_index.py
Проверочен скрипт за кошничния индекс (transform.basket_index) и
неговата фигура (charts.plot_basket_index).

Първата част работи върху ръчно построени панели с предвидими
стойности:
  - два продукта с неподвижни цени — индексът е точно 100 навсякъде;
  - единият поскъпва с 10% — крайната стойност е геометричната
    средна sqrt(1.1) x 100 (проверка срещу аналитично изчислената
    стойност, а не срещу повторение на кода);
  - липсваща седмична стойност — продуктът излиза от средната само
    за тази седмица, видимо в products_used;
  - късно появил се продукт — базата му е първата налична цена и
    първото му отношение е 1;
  - нулева цена предизвиква явна грешка;
  - празен панел връща празен резултат.

Втората част е цялостна: контролната база от check_data_access се
прекарва през целия поток data_access -> transform -> basket_index и
крайните стойности се сверяват с аналитично изчислените от известните
контролни цени. Накрая се генерира фигура и се проверява, че е
валиден PNG файл.

Стартиране от корена на проекта:
    python analysis/check_index.py
"""

import math
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from analysis import charts, data_access, transform
from analysis.check_data_access import build_control_db


CHECKS: list[tuple[str, bool]] = []


def check(name: str, condition: bool) -> None:
    CHECKS.append((name, condition))
    print(f"  {'OK ' if condition else 'FAIL'}  {name}")


def close(a: float, b: float, tol: float = 1e-9) -> bool:
    return abs(a - b) <= tol


def weeks(n: int) -> list[date]:
    return [date(2026, 2, 2) + timedelta(weeks=i) for i in range(n)]


def main() -> int:
    w = weeks(5)

    print("Проверка 1: неподвижни цени дават индекс точно 100")
    flat = pd.DataFrame({201: [2.0] * 5, 202: [5.0] * 5},
                        index=pd.Index(w, name="week"))
    idx = transform.basket_index(flat)
    check("всички стойности са точно 100",
          all(close(v, 100.0) for v in idx["index_value"]))
    check("products_used е 2 през всички седмици",
          (idx["products_used"] == 2).all())

    print("Проверка 2: поскъпване с 10% при един от два продукта")
    up = flat.copy()
    up.loc[w[4], 201] = 2.2  # +10% в последната седмица
    idx_up = transform.basket_index(up)
    expected = math.sqrt(1.1) * 100  # геометрична средна на 1.1 и 1.0
    check("базовата седмица е точно 100",
          close(idx_up["index_value"].iloc[0], 100.0))
    check(f"крайната стойност е sqrt(1.1) x 100 = {expected:.4f}",
          close(idx_up["index_value"].iloc[-1], expected))

    print("Проверка 3: липсваща стойност излиза от средната за седмицата")
    gap = up.copy()
    gap.loc[w[2], 202] = np.nan
    idx_gap = transform.basket_index(gap)
    check("products_used пада до 1 в седмицата с липса",
          idx_gap.loc[w[2], "products_used"] == 1)
    check("индексът в тази седмица стъпва само на наличния продукт (100)",
          close(idx_gap.loc[w[2], "index_value"], 100.0))
    check("останалите седмици не са засегнати",
          close(idx_gap["index_value"].iloc[-1], expected))

    print("Проверка 4: късно появил се продукт")
    late = flat.copy()
    late[203] = [np.nan, np.nan, 3.0, 3.0, 3.3]  # влиза от седмица 3
    idx_late = transform.basket_index(late)
    check("първата поява влиза с отношение 1 (индексът остава 100)",
          close(idx_late.loc[w[2], "index_value"], 100.0))
    # Крайна седмица: отношения 1.0, 1.0 и 1.1 -> куб. корен от 1.1
    expected_late = (1.1 ** (1 / 3)) * 100
    check("крайната стойност е геометрична средна на трите отношения",
          close(idx_late["index_value"].iloc[-1], expected_late))
    check("products_used е 2, 2, 3, 3, 3",
          list(idx_late["products_used"]) == [2, 2, 3, 3, 3])

    print("Проверка 5: явни провали и празен вход")
    bad = flat.copy()
    bad.loc[w[0], 201] = 0.0
    raises = False
    try:
        transform.basket_index(bad)
    except ValueError:
        raises = True
    check("нулева цена предизвиква ValueError", raises)
    empty = transform.basket_index(pd.DataFrame())
    check("празен панел връща празен DataFrame с очакваните колони",
          empty.empty and list(empty.columns) == ["index_value",
                                                  "products_used"])

    print("Проверка 6: цялостно — контролна база до индекс и фигура")
    tmp_dir = Path(tempfile.mkdtemp(prefix="check_index_"))
    control_db = str(tmp_dir / "control.db")
    build_control_db(control_db)

    # lidl: млякото върви 2.10 -> 2.45 (отношение 7/6), кафето е
    # неподвижно (отношение 1) -> краен индекс sqrt(7/6) x 100.
    obs = data_access.load_price_observations(control_db, sources=["lidl"])
    panel, _ = transform.balanced_panel(
        transform.weekly_price_matrix(transform.weekly_regular_prices(obs)))
    idx_lidl = transform.basket_index(panel)
    expected_lidl = math.sqrt((2.10 + 0.05 * 7) / 2.10) * 100
    check("lidl: базова седмица 100, крайна sqrt(2.45/2.10) x 100",
          close(idx_lidl["index_value"].iloc[0], 100.0)
          and close(idx_lidl["index_value"].iloc[-1], expected_lidl))
    check("lidl: и двата продукта участват през всичките 8 седмици",
          (idx_lidl["products_used"] == 2).all() and len(idx_lidl) == 8)

    # ebag: яйцата вървят 3.20 -> 3.34, олиото е неподвижно.
    obs_eb = data_access.load_price_observations(control_db, sources=["ebag"])
    panel_eb, _ = transform.balanced_panel(
        transform.weekly_price_matrix(transform.weekly_regular_prices(obs_eb)))
    idx_eb = transform.basket_index(panel_eb)
    expected_eb = math.sqrt((3.20 + 0.02 * 7) / 3.20) * 100
    check("ebag: крайната стойност съответства на контролните цени",
          close(idx_eb["index_value"].iloc[-1], expected_eb))

    out = charts.plot_basket_index(
        {"lidl (контролна база)": idx_lidl,
         "ebag (контролна база)": idx_eb},
        title="Контролен кошничен индекс",
        filename="control_basket_index.png",
        output_dir=tmp_dir,
    )
    check("фигурата е създадена и не е празна",
          out.exists() and out.stat().st_size > 10_000)
    with open(out, "rb") as fh:
        signature = fh.read(8)
    check("файлът е валиден PNG (подпис)",
          signature == b"\x89PNG\r\n\x1a\n")

    print(f"\nФигура за визуален преглед: {out}")

    failed = [name for name, ok in CHECKS if not ok]
    print(f"Резултат: {len(CHECKS) - len(failed)}/{len(CHECKS)} успешни проверки.")
    if failed:
        print("Неуспешни: " + "; ".join(failed))
        return 1
    return 0


if __name__ == "__main__":
    import logging
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s [%(levelname)s] %(message)s")
    sys.exit(main())