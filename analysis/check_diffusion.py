"""
check_diffusion.py
Проверочен скрипт за дифузията на ценовите промени
(transform.price_change_diffusion) и нейната фигура
(charts.plot_diffusion).

Първата част работи върху ръчно построен панел с предвидими промени:
  - продукт, който поскъпва всяка седмица;
  - продукт с непроменена цена;
  - продукт с еднократно поевтиняване;
  - липсваща стойност, която изважда продукта от сравнението само за
    двете съседни седмици;
  - първата седмица не участва (няма предходна);
  - дяловете се събират до 1;
  - панел с под две седмици и празен панел връщат празен резултат.

Втората част е цялостна: контролната база от check_data_access се
прекарва през целия поток до дифузия и стойностите се сверяват с
аналитично изчислените (мляко, което поскъпва всяка седмица, и кафе с
непроменена цена дават точно 50% поскъпнали при 2 съпоставими).
Накрая се генерира фигура и се проверява, че е валиден PNG и че
легендата не застъпва чертожното поле.

Стартиране от корена на проекта:
    python analysis/check_diffusion.py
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
    w = weeks(5)

    # Ръчен панел: A поскъпва всяка седмица; B е неподвижен; C
    # поевтинява еднократно в седмица 3 и после е неподвижен.
    panel = pd.DataFrame({
        101: [1.00, 1.10, 1.20, 1.30, 1.40],   # A: нагоре всяка седмица
        102: [2.00, 2.00, 2.00, 2.00, 2.00],   # B: без промяна
        103: [5.00, 5.00, 4.50, 4.50, 4.50],   # C: надолу в седмица 3
    }, index=pd.Index(w, name="week"))

    print("Проверка 1: броене върху ръчния панел")
    diff = transform.price_change_diffusion(panel)
    check("първата седмица не участва (4 резултатни седмици)",
          list(diff.index) == w[1:])
    check("седмица 2: 1 нагоре, 0 надолу, 2 без промяна",
          (diff.loc[w[1], ["n_up", "n_down", "n_unchanged"]].tolist()
           == [1, 0, 2]))
    check("седмица 3: 1 нагоре, 1 надолу, 1 без промяна",
          (diff.loc[w[2], ["n_up", "n_down", "n_unchanged"]].tolist()
           == [1, 1, 1]))
    check("съпоставимите са 3 през всички седмици",
          (diff["n_comparable"] == 3).all())
    check("дяловете се събират до 1 във всяка седмица",
          np.allclose(diff[["share_up", "share_down",
                            "share_unchanged"]].sum(axis=1), 1.0))
    check("делът на поскъпналите в седмица 3 е точно 1/3",
          abs(diff.loc[w[2], "share_up"] - 1 / 3) < 1e-12)

    print("Проверка 2: липсваща стойност изважда продукта по двойки")
    gap = panel.copy()
    gap.loc[w[3], 103] = np.nan  # C липсва в седмица 4
    diff_gap = transform.price_change_diffusion(gap)
    check("седмица 4: съпоставими 2 (C няма текуща цена)",
          diff_gap.loc[w[3], "n_comparable"] == 2)
    check("седмица 5: съпоставими 2 (C няма предходна цена)",
          diff_gap.loc[w[4], "n_comparable"] == 2)
    check("останалите седмици запазват 3 съпоставими",
          diff_gap.loc[[w[1], w[2]], "n_comparable"].tolist() == [3, 3])

    print("Проверка 3: празни и къси входове")
    empty = transform.price_change_diffusion(pd.DataFrame())
    one_week = transform.price_change_diffusion(panel.iloc[:1])
    check("празен панел връща празен резултат с очакваните колони",
          empty.empty and list(empty.columns)[:4]
          == ["n_up", "n_down", "n_unchanged", "n_comparable"])
    check("панел с една седмица също връща празен резултат",
          one_week.empty)

    print("Проверка 4: цялостно — контролна база до дифузия")
    tmp_dir = Path(tempfile.mkdtemp(prefix="check_diffusion_"))
    control_db = str(tmp_dir / "control.db")
    build_control_db(control_db)

    # lidl: млякото поскъпва всяка седмица, кафето е неподвижно →
    # всяка седмица 1 нагоре и 1 без промяна при 2 съпоставими.
    obs = data_access.load_price_observations(control_db, sources=["lidl"])
    panel_l, _ = transform.balanced_panel(
        transform.weekly_price_matrix(transform.weekly_regular_prices(obs)))
    diff_l = transform.price_change_diffusion(panel_l)
    check("lidl: 7 дифузионни седмици от 8 седмици данни",
          len(diff_l) == 7)
    check("lidl: всяка седмица по 1 поскъпнал и 1 непроменен",
          (diff_l["n_up"] == 1).all() and (diff_l["n_down"] == 0).all()
          and (diff_l["n_unchanged"] == 1).all())
    check("lidl: делът на поскъпналите е точно 0,5 навсякъде",
          np.allclose(diff_l["share_up"], 0.5))

    # ebag: яйцата поскъпват всяка седмица, олиото е неподвижно.
    obs_eb = data_access.load_price_observations(control_db, sources=["ebag"])
    panel_eb, _ = transform.balanced_panel(
        transform.weekly_price_matrix(transform.weekly_regular_prices(obs_eb)))
    diff_eb = transform.price_change_diffusion(panel_eb)
    check("ebag: същата структура (1 нагоре, 1 непроменен, дял 0,5)",
          (diff_eb["n_up"] == 1).all()
          and np.allclose(diff_eb["share_up"], 0.5))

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
        out = charts.plot_diffusion(
            diff_l,
            title="Контролна дифузия",
            filename="control_diffusion.png",
            output_dir=tmp_dir,
        )
    finally:
        charts._save = orig_save

    check("файлът е създаден и не е празен",
          out.exists() and out.stat().st_size > 10_000)
    with open(out, "rb") as fh:
        signature = fh.read(8)
    check("файлът е валиден PNG (подпис)",
          signature == b"\x89PNG\r\n\x1a\n")
    check("легендата не се застъпва с полето на графиката",
          overlap_result.get("overlap") is False)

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