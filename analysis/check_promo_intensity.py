"""
check_promo_intensity.py
Проверочен скрипт за промоционалната интензивност
(transform.promo_intensity) и нейната фигура
(charts.plot_promo_intensity).

Първата част работи върху ръчно построени флагове и панел:
  - известен промоционален календар дава точни бройки и дялове;
  - продукт без наблюдение в дадена седмица излиза от знаменателя;
  - продукт извън панела не участва, дори да има промоции;
  - седмица извън флаговата матрица се приема без промоция;
  - празни входове връщат празен резултат.

Втората част е цялостна: контролната база от check_data_access се
прекарва през целия поток до интензивност и стойностите се сверяват
с известния контролен календар (кафето е в промоция точно в седмици
3 и 4, олиото точно в седмица 6). Накрая се генерира фигура и се
проверява, че е валиден PNG и че легендата не застъпва полето.

Стартиране от корена на проекта:
    python analysis/check_promo_intensity.py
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
    idx = pd.Index(w, name="week")

    # Панел от два продукта; продукт 202 няма наблюдение в седмица 3.
    panel = pd.DataFrame({
        201: [1.00, 1.00, 1.00, 1.00],
        202: [2.00, 2.00, np.nan, 2.00],
    }, index=idx)

    # Флагове: 201 е в промоция в седмици 1 и 2; 202 в седмица 3
    # (когато е ненаблюдаван) и в седмица 4; продукт 999 е извън
    # панела и промоциите му не бива да участват.
    flags = pd.DataFrame({
        201: [True, True, False, False],
        202: [False, False, True, True],
        999: [True, True, True, True],
    }, index=idx)

    print("Проверка 1: броене върху ръчните структури")
    out = transform.promo_intensity(flags, panel)
    check("седмица 1: 1 промоция от 2 наблюдавани (дял 0,5)",
          out.loc[w[0], "n_promo"] == 1 and out.loc[w[0], "n_observed"] == 2
          and abs(out.loc[w[0], "share_promo"] - 0.5) < 1e-12)
    check("седмица 3: знаменателят пада до 1 (202 е ненаблюдаван)",
          out.loc[w[2], "n_observed"] == 1)
    check("седмица 3: флагът на ненаблюдавания продукт не се брои",
          out.loc[w[2], "n_promo"] == 0)
    check("седмица 4: 1 промоция от 2 наблюдавани",
          out.loc[w[3], "n_promo"] == 1 and out.loc[w[3], "n_observed"] == 2)
    check("продукт извън панела (999) не участва никъде",
          (out["n_promo"] <= 2).all() and out["n_promo"].sum() == 3)

    print("Проверка 2: седмица извън флаговата матрица")
    flags_short = flags.iloc[:3]  # без последната седмица
    out_short = transform.promo_intensity(flags_short, panel)
    check("липсваща седмица във флаговете се приема без промоция",
          out_short.loc[w[3], "n_promo"] == 0
          and out_short.loc[w[3], "n_observed"] == 2)

    print("Проверка 3: празни входове")
    check("празни флагове връщат празен резултат",
          transform.promo_intensity(pd.DataFrame(), panel).empty)
    check("празен панел връща празен резултат",
          transform.promo_intensity(flags, pd.DataFrame()).empty)

    print("Проверка 4: цялостно — контролна база до интензивност")
    tmp_dir = Path(tempfile.mkdtemp(prefix="check_promo_"))
    control_db = str(tmp_dir / "control.db")
    build_control_db(control_db)

    # lidl: кафето (продукт 2) е в промоция точно в седмици 3 и 4 от
    # осем; панелът е мляко + кафе → дял 0,5 в тези две седмици.
    obs = data_access.load_price_observations(control_db, sources=["lidl"])
    panel_l, _ = transform.balanced_panel(
        transform.weekly_price_matrix(transform.weekly_regular_prices(obs)))
    flags_l = transform.weekly_promo_flags(obs)
    out_l = transform.promo_intensity(flags_l, panel_l)
    promo_weeks_l = [wk for wk in out_l.index if out_l.loc[wk, "n_promo"] > 0]
    check("lidl: точно 2 промоционални седмици от 8",
          len(out_l) == 8 and len(promo_weeks_l) == 2)
    check("lidl: делът в промоционалните седмици е точно 0,5",
          np.allclose(out_l.loc[promo_weeks_l, "share_promo"], 0.5))
    check("lidl: извън тях делът е 0",
          (out_l.drop(promo_weeks_l)["share_promo"] == 0).all())

    # ebag: олиото (продукт 4) е в промоция точно в седмица 6.
    obs_eb = data_access.load_price_observations(control_db, sources=["ebag"])
    panel_eb, _ = transform.balanced_panel(
        transform.weekly_price_matrix(transform.weekly_regular_prices(obs_eb)))
    flags_eb = transform.weekly_promo_flags(obs_eb)
    out_eb = transform.promo_intensity(flags_eb, panel_eb)
    check("ebag: точно 1 промоционална седмица с дял 0,5",
          int((out_eb["n_promo"] > 0).sum()) == 1
          and np.allclose(out_eb.loc[out_eb["n_promo"] > 0,
                                     "share_promo"], 0.5))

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
        out_fig = charts.plot_promo_intensity(
            out_l,
            label="Контролен панел (2 продукта)",
            title="Контролна промоционална интензивност",
            filename="control_promo_intensity.png",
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