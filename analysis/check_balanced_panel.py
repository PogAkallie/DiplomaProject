"""
check_balanced_panel.py
Проверочен скрипт за балансирания панел в analysis/transform.py.

Първата част работи върху ръчно построена матрица с контролирани
дялове на присъствие (100%, 90%, 80%, 50%), за да провери:
  - изчисляването на дела на присъствие;
  - прилагането на прага с >= (продукт с точно 80% остава при праг 0.8);
  - че вътрешните празнини на запазените продукти НЕ се запълват;
  - че невалиден праг предизвиква явна грешка;
  - таблицата за чувствителност.

Втората част е цялостна: контролната база от check_data_access се
прекарва през data_access (филтрирана по източник) → transform →
balanced_panel, за да се потвърди правилото "панел за всяка платформа
поотделно" — продуктите на tmarket, събирани само в собствения му
активен период, имат пълно присъствие спрямо СОБСТВЕНИЯ си календар.

Стартиране от корена на проекта:
    python analysis/check_balanced_panel.py
"""

import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from analysis import data_access, transform
from analysis.check_data_access import build_control_db


CHECKS: list[tuple[str, bool]] = []


def check(name: str, condition: bool) -> None:
    CHECKS.append((name, condition))
    print(f"  {'OK ' if condition else 'FAIL'}  {name}")


def build_control_matrix() -> pd.DataFrame:
    """
    Матрица 10 седмици × 4 продукта с контролирани дялове:
      101 — 10/10 седмици (100%)
      102 —  9/10 седмици (90%, липсва седмица 4)
      103 —  8/10 седмици (80%, липсват седмици 1 и 7)
      104 —  5/10 седмици (50%, появява се от седмица 6)
    """
    weeks = [date(2026, 2, 2) + timedelta(weeks=i) for i in range(10)]
    m = pd.DataFrame(index=pd.Index(weeks, name="week"))
    m[101] = [2.0 + 0.01 * i for i in range(10)]
    m[102] = [3.0 + 0.01 * i for i in range(10)]
    m.loc[weeks[4], 102] = np.nan
    m[103] = [4.0 + 0.01 * i for i in range(10)]
    m.loc[[weeks[1], weeks[7]], 103] = np.nan
    m[104] = [np.nan] * 5 + [5.0 + 0.01 * i for i in range(5)]
    m.columns.name = "product_id"
    return m


def main() -> int:
    m = build_control_matrix()

    print("Проверка 1: дял на присъствие")
    cov = transform.product_coverage(m)
    check("дяловете са 1.0 / 0.9 / 0.8 / 0.5",
          cov.round(2).to_dict() == {101: 1.0, 102: 0.9, 103: 0.8, 104: 0.5})

    print("Проверка 2: праг 0.8 (по подразбиране)")
    panel, cov_all = transform.balanced_panel(m)
    check("запазени са точно продуктите 101, 102 и 103",
          list(panel.columns) == [101, 102, 103])
    check("продукт с точно 80% присъствие ОСТАВА (прагът е >=)",
          103 in panel.columns)
    check("късно появилият се продукт (50%) е изключен",
          104 not in panel.columns)
    check("вътрешните празнини на запазените продукти не са запълнени",
          panel.isna().sum().to_dict() == {101: 0, 102: 1, 103: 2})
    check("всичките 10 седмици са запазени", len(panel) == 10)
    check("coverage се връща за ВСИЧКИ продукти, вкл. изключените",
          set(cov_all.index) == {101, 102, 103, 104})

    print("Проверка 3: гранични прагове")
    strict, _ = transform.balanced_panel(m, min_coverage=1.0)
    check("праг 1.0 оставя само продукта с пълно присъствие",
          list(strict.columns) == [101])
    loose, _ = transform.balanced_panel(m, min_coverage=0.5)
    check("праг 0.5 запазва и четирите продукта",
          list(loose.columns) == [101, 102, 103, 104])
    bad_raises = False
    try:
        transform.balanced_panel(m, min_coverage=0.0)
    except ValueError:
        bad_raises = True
    check("невалиден праг предизвиква ValueError", bad_raises)

    print("Проверка 4: таблица за чувствителност")
    sens = transform.coverage_sensitivity(m)
    kept = dict(zip(sens["threshold"], sens["products_kept"]))
    check("бройките по прагове са 4/3/3/3/2/1",
          kept == {0.5: 4, 0.6: 3, 0.7: 3, 0.8: 3, 0.9: 2, 1.0: 1})
    check("дяловете съответстват на бройките",
          (sens["share_kept"] == sens["products_kept"] / 4).all())

    print("Проверка 5: цялостно — панел за всяка платформа поотделно")
    tmp_dir = tempfile.mkdtemp(prefix="check_panel_")
    control_db = str(Path(tmp_dir) / "control.db")
    build_control_db(control_db)

    # tmarket: собствен календар от 4 активни седмици → dom продуктът
    # има пълно присъствие спрямо НЕГО (heuristic е изключен от достъпа)
    obs_tm = data_access.load_price_observations(control_db, sources=["tmarket"])
    matrix_tm = transform.weekly_price_matrix(
        transform.weekly_regular_prices(obs_tm))
    panel_tm, cov_tm = transform.balanced_panel(matrix_tm)
    check("матрицата на tmarket обхваща само собствените му 4 седмици",
          matrix_tm.shape == (4, 1))
    check("продуктът на tmarket има присъствие 100% спрямо своя календар",
          cov_tm.round(2).to_dict() == {5: 1.0})

    # lidl + ebag: 8 седмици, всички продукти пълни → панел = матрица
    obs_le = data_access.load_price_observations(
        control_db, sources=["lidl", "ebag"])
    matrix_le = transform.weekly_price_matrix(
        transform.weekly_regular_prices(obs_le))
    panel_le, _ = transform.balanced_panel(matrix_le)
    check("при пълно присъствие панелът съвпада с матрицата",
          panel_le.equals(matrix_le))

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