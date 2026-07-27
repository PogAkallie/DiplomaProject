"""
check_assortment.py
Проверочен скрипт за показателите на ротационния асортимент
(transform.weekly_assortment, transform.repeat_price_stability) и
фигурата на асортимента (charts.plot_weekly_assortment).

Първата част работи върху ръчно построена седмична таблица с
предвидима структура на появите:
  - продукт, присъстващ в няколко поредни седмици;
  - продукт с единствена поява;
  - продукт с повторна поява след пропусната седмица;
  - първата седмица е изцяло от "нови" по определение;
  - сборът нови + повторени дава наблюдаваните във всяка седмица;
  - продукт с едно наблюдение не участва в повторенията;
  - празен вход връща празен резултат.

Втората част е цялостна: контролната база от check_data_access се
прекарва през целия поток и стойностите се сверяват с известната
структура (двата продукта на всяка платформа присъстват през
всичките 8 седмици; млякото поскъпва между първата и последната
поява точно 7/6 пъти, кафето остава без промяна). Накрая се генерира
фигура и се проверява, че е валиден PNG и че легендата не застъпва
чертожното поле.

Стартиране от корена на проекта:
    python analysis/check_assortment.py
"""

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


def weeks(n: int) -> list[date]:
    return [date(2026, 3, 2) + timedelta(weeks=i) for i in range(n)]


def main() -> int:
    w = weeks(4)

    # Ръчна седмична таблица: A е в седмици 1–3; B само в седмица 2;
    # C е в седмици 2 и 4 (повторна поява след пропуск).
    weekly = pd.DataFrame({
        "product_id": [301, 301, 301, 302, 303, 303],
        "week":       [w[0], w[1], w[2], w[1], w[1], w[3]],
        "price_regular": [1.00, 1.00, 1.20, 2.00, 3.00, 3.00],
    })

    print("Проверка 1: структура на асортимента върху ръчната таблица")
    out = transform.weekly_assortment(weekly)
    check("седмица 1: 1 наблюдаван, 1 нов, 0 повторени",
          out.loc[w[0]].tolist()[:3] == [1, 1, 0])
    check("седмица 2: 3 наблюдавани, 2 нови (B и C), 1 повторен (A)",
          out.loc[w[1]].tolist()[:3] == [3, 2, 1])
    check("седмица 3: 1 наблюдаван, 0 нови, 1 повторен",
          out.loc[w[2]].tolist()[:3] == [1, 0, 1])
    check("седмица 4: повторната поява на C не е \"нова\"",
          out.loc[w[3]].tolist()[:3] == [1, 0, 1])
    check("нови + повторени = наблюдавани във всяка седмица",
          (out["n_new"] + out["n_repeated"] == out["n_observed"]).all())
    check("делът на новите в седмица 2 е точно 2/3",
          abs(out.loc[w[1], "share_new"] - 2 / 3) < 1e-12)

    print("Проверка 2: стабилност при повторна поява")
    stab = transform.repeat_price_stability(weekly)
    check("участват само A и C (B има една поява)",
          sorted(stab.index) == [301, 303])
    check("A: 3 седмици, отношение точно 1,20",
          stab.loc[301, "n_weeks"] == 3
          and abs(stab.loc[301, "relative"] - 1.20) < 1e-12)
    check("C: 2 седмици, отношение точно 1 (без промяна)",
          stab.loc[303, "n_weeks"] == 2
          and stab.loc[303, "relative"] == 1.0)

    print("Проверка 3: празни входове")
    check("празна таблица дава празен асортимент",
          transform.weekly_assortment(pd.DataFrame(
              columns=["product_id", "week", "price_regular"])).empty)
    check("празна таблица дава празни повторения",
          transform.repeat_price_stability(pd.DataFrame(
              columns=["product_id", "week", "price_regular"])).empty)

    print("Проверка 4: цялостно — контролна база")
    tmp_dir = Path(tempfile.mkdtemp(prefix="check_assortment_"))
    control_db = str(tmp_dir / "control.db")
    build_control_db(control_db)

    obs = data_access.load_price_observations(control_db, sources=["lidl"])
    weekly_l = transform.weekly_regular_prices(obs)
    out_l = transform.weekly_assortment(weekly_l)
    check("lidl: първата седмица е 2 нови, останалите 7 са 2 повторени",
          out_l.iloc[0][["n_new", "n_repeated"]].tolist() == [2, 0]
          and (out_l.iloc[1:]["n_repeated"] == 2).all()
          and (out_l.iloc[1:]["n_new"] == 0).all())

    stab_l = transform.repeat_price_stability(weekly_l)
    check("lidl: млякото е с отношение точно 7/6, кафето точно 1",
          np.isclose(stab_l.loc[1, "relative"], (2.10 + 0.05 * 7) / 2.10)
          and stab_l.loc[2, "relative"] == 1.0)
    check("lidl: и двата продукта имат по 8 седмици наблюдения",
          (stab_l["n_weeks"] == 8).all())

    print("Проверка 5: фигура — валиден PNG и легенда извън полето")
    overlap_result = {}
    orig_save = charts._save

    def probing_save(fig, filename, output_dir=None):
        fig.canvas.draw()
        ax = fig.axes[0]
        legend = ax.get_legend()
        overlap_result["overlap"] = bool(ax.get_window_extent().overlaps(
            legend.get_window_extent()))
        return orig_save(fig, filename, output_dir)

    charts._save = probing_save
    try:
        out_fig = charts.plot_weekly_assortment(
            out_l,
            title="Контролна структура на асортимента",
            filename="control_assortment.png",
            output_dir=tmp_dir,
        )
    finally:
        charts._save = orig_save

    check("файлът е създаден и не е празен",
          out_fig.exists() and out_fig.stat().st_size > 10_000)
    with open(out_fig, "rb") as fh:
        signature = fh.read(8)
    check("файлът е валиден PNG (подпис)",
          signature == b"\x89PNG\r\n\x1a\n")
    check("легендата не се застъпва с полето на графиката",
          overlap_result.get("overlap") is False)

    print(f"\nФигура за визуален преглед: {out_fig}")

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