"""
check_charts.py
Проверочен скрипт за analysis/charts.py и weekly_promo_flags.

Проверява:
  1. Промоционалните флагове: булева матрица седмици × продукти с
     True точно в контролните промоционални седмици (кафе — седмици
     2 и 3; олио — седмица 5).
  2. Генерирането на фигура от контролната база: файлът съществува,
     не е празен и започва с PNG подпис; продукт без стойности се
     пропуска с предупреждение, без грешка.
  3. Единният стил се прилага (серифен шрифт, 300 dpi).
  4. Легендата стои извън чертожното поле.
  5. Фигурата с отделни графики по продукт показва и промоционалната
     цена, по една графика на продукт, а легендата не закрива нито
     една от тях.

Фигурата се записва във временна директория и пътят се отпечатва,
за да може да бъде разгледана и на око.

Стартиране от корена на проекта:
    python analysis/check_charts.py
"""

import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import matplotlib.pyplot as plt

from analysis import charts, data_access, transform
from analysis.check_data_access import build_control_db


CHECKS: list[tuple[str, bool]] = []


def check(name: str, condition: bool) -> None:
    CHECKS.append((name, condition))
    print(f"  {'OK ' if condition else 'FAIL'}  {name}")


def main() -> int:
    tmp_dir = Path(tempfile.mkdtemp(prefix="check_charts_"))
    control_db = str(tmp_dir / "control.db")
    build_control_db(control_db)

    obs = data_access.load_price_observations(control_db)
    weekly = transform.weekly_regular_prices(obs)
    flags = transform.weekly_promo_flags(obs)

    # Контролните данни започват в неделя 1 февруари 2026 → ISO
    # седмицата е с понеделник 26 януари; стъпката е 7 дни.
    w0 = date(2026, 1, 26)
    weeks = [w0 + timedelta(weeks=i) for i in range(8)]

    print("Проверка 1: седмични промоционални флагове")
    check("матрицата е 8 седмици × 5 продукта (без heuristic)",
          flags.shape == (8, 5))
    check("кафето (продукт 2) е с промоция точно в седмици 3 и 4",
          [w for w in flags.index if flags.loc[w, 2]]
          == [weeks[2], weeks[3]])
    check("олиото (продукт 4) е с промоция точно в седмица 6",
          [w for w in flags.index if flags.loc[w, 4]] == [weeks[5]])
    check("млякото (продукт 1) няма нито една промоционална седмица",
          not flags[1].any())
    check("общият брой промоционални седмици е 3",
          int(flags.to_numpy().sum()) == 3)

    print("Проверка 2: генериране на фигура")
    out = charts.plot_price_trajectories(
        weekly,
        product_ids=[1, 2, 5, 999],  # 999 не съществува — да се пропусне
        promo_flags=flags,
        title="Контролна фигура",
        filename="control_trajectories.png",
        output_dir=tmp_dir,
    )
    check("файлът е създаден", out.exists())
    check("файлът не е празен", out.stat().st_size > 10_000)
    with open(out, "rb") as fh:
        signature = fh.read(8)
    check("файлът е валиден PNG (подпис)",
          signature == b"\x89PNG\r\n\x1a\n")

    print("Проверка 3: единен стил")
    charts.apply_thesis_style()
    check("шрифтовото семейство е серифно",
          plt.rcParams["font.family"] == ["serif"])
    check("разделителната способност при запис е 300 dpi",
          plt.rcParams["savefig.dpi"] == 300)

    print("Проверка 5: легендата стои извън чертожното поле")
    overlap_result = {}
    orig_save = charts._save

    def probing_save(fig, filename, output_dir=None):
        fig.canvas.draw()
        ax = fig.axes[0]
        legend = ax.get_legend()
        # bool(...) привежда резултата от numpy тип към вградения,
        # за да работи строгата проверка "is False" по-долу.
        overlap_result["overlap"] = bool(ax.get_window_extent().overlaps(
            legend.get_window_extent()))
        return orig_save(fig, filename, output_dir)

    charts._save = probing_save
    try:
        charts.plot_price_trajectories(
            weekly,
            product_ids=[1, 2],
            promo_flags=flags,
            title="Контролна проверка на легендата",
            filename="control_legend.png",
            output_dir=tmp_dir,
        )
    finally:
        charts._save = orig_save
    check("легендата не се застъпва с полето на графиката",
          overlap_result.get("overlap") is False)

    print("Проверка 6: отделни графики с промоционална цена")
    layout = {}

    def probing_panels(fig, filename, output_dir=None):
        fig.canvas.draw()
        visible = [ax for ax in fig.axes if ax.get_visible()]
        layout["panels"] = len(visible)
        legend = fig.axes[0].get_legend()
        layout["entries"] = [t.get_text() for t in legend.get_texts()]
        layout["overlap"] = any(bool(ax.get_window_extent().overlaps(
            legend.get_window_extent())) for ax in visible)
        layout["titles"] = [ax.get_title(loc="left") for ax in visible]
        return orig_save(fig, filename, output_dir)

    charts._save = probing_panels
    try:
        panels = charts.plot_price_trajectories(
            weekly,
            product_ids=[1, 2, 4],
            labels={1: "Мляко", 2: "Кафе", 4: "Олио"},
            promo_prices=transform.weekly_promo_prices(obs),
            panel_notes={2: "промоция в 2 седмици"},
            title="Контролни графики по продукт",
            filename="control_panels.png",
            output_dir=tmp_dir,
        )
    finally:
        charts._save = orig_save
    check("по една графика на продукт", layout.get("panels") == 3)
    check("наименованието стои над всяка графика",
          layout.get("titles") == ["Мляко", "Кафе", "Олио"])
    check("легендата обяснява редовната и промоционалната цена",
          layout.get("entries") == ["Редовна цена", "Промоционална цена"])
    check("легендата не се застъпва с нито една графика",
          layout.get("overlap") is False)
    check("файлът е валиден PNG (подпис)",
          panels.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n")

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