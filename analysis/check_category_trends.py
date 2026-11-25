"""
check_category_trends.py
Проверочен скрипт за хронологичния ред на цените по категории
(transform.category_trends) и за неговата фигура
(charts.plot_category_trends).

Хронологичният ред по категории не е ново изчисление, а разгръщане на
вече проверените показатели във времето. Затова проверките изискват
точно съвпадение с тях:
  - стойността на всяка категория във всяка седмица съвпада с
    category_index;
  - доверителната ивица на всяка категория съвпада с basket_index_ci,
    приложена само към продуктите на категорията, със същото зърно;
  - при една единствена категория резултатът възпроизвежда общия
    кошничен индекс и неговата ивица.
Освен това се проверява броят продукти с цена през всяка седмица,
нулевата ширина на ивицата при категория с един продукт и
възпроизводимостта, както и че фигурата има по една графика на
категория в зададения ред и обща вертикална скала.

Стартиране от корена на проекта:
    python analysis/check_category_trends.py
"""

import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from analysis import charts, transform


CHECKS: list[tuple[str, bool]] = []


def check(name: str, condition: bool) -> None:
    CHECKS.append((name, condition))
    print(f"  {'OK ' if condition else 'FAIL'}  {name}")


def weeks(n: int) -> list[date]:
    return [date(2026, 3, 2) + timedelta(weeks=i) for i in range(n)]


def main() -> int:
    w = weeks(4)

    # Напитките (1, 2, 3) поскъпват постепенно, като продукт 2 липсва в
    # седмица 2; млечният продукт 4 поевтинява с 20% в седмица 3;
    # продукт 5 е без категория и не се движи.
    panel = pd.DataFrame(
        index=pd.Index(w, name="week"),
        data={
            1: [10.0, 10.5, 11.0, 11.0],
            2: [20.0, np.nan, 21.0, 22.0],
            3: [5.0, 5.0, 5.0, 5.5],
            4: [8.0, 8.0, 6.4, 6.4],
            5: [3.0, 3.0, 3.0, 3.0],
        },
    )
    categories = pd.Series({1: "Напитки", 2: "Напитки", 3: "Напитки",
                            4: "Млечни и яйца", 5: None})
    leading = categories.fillna("Без категория")

    print("Проверка 1: стойности по категории")
    trends = transform.category_trends(panel, categories)
    by_category = transform.category_index(panel, leading)
    check("таблицата е „дълга“: по един ред за седмица и категория",
          len(trends) == len(w) * by_category.shape[1])
    check("без повторни извадки няма колони за ивицата",
          list(trends.columns) == ["week", "category", "index_value", "products_used"])
    matches = all(
        np.allclose(
            trends.loc[trends["category"] == name].sort_values("week")["index_value"],
            by_category[name].to_numpy())
        for name in by_category.columns)
    check("стойността на всяка категория съвпада с category_index", matches)
    milk = trends[trends["category"] == "Млечни и яйца"].set_index("week")["index_value"]
    check("млечните поевтиняват точно с 20% в третата седмица",
          bool(np.isclose(milk.loc[w[2]], 80.0)))
    other = trends[trends["category"] == "Без категория"]["index_value"]
    check("продуктът без категория остава в своя група на 100",
          bool(np.allclose(other, 100.0)))

    print("Проверка 2: брой продукти по седмици")
    drinks_used = (trends[trends["category"] == "Напитки"]
                   .set_index("week")["products_used"])
    check("в седмицата с липсващ продукт напитките са 2, иначе 3",
          list(drinks_used) == [3, 2, 3, 3])

    print("Проверка 3: доверителна ивица по категории")
    with_ci = transform.category_trends(panel, categories, n_boot=400, seed=11)
    drinks = with_ci[with_ci["category"] == "Напитки"].set_index("week")
    expected = transform.basket_index_ci(panel[[1, 2, 3]], n_boot=400, seed=11)
    check("ивицата на категорията е basket_index_ci само върху нейните продукти",
          bool(np.allclose(drinks["ci_low"], expected["ci_low"]))
          and bool(np.allclose(drinks["ci_high"], expected["ci_high"])))
    check("в базовата седмица ивицата е точно 100",
          bool(np.allclose(with_ci.loc[with_ci["week"] == w[0], ["ci_low", "ci_high"]],
                           100.0)))
    single = with_ci[with_ci["category"] == "Млечни и яйца"]
    check("категория с един продукт има ивица с нулева ширина",
          bool(np.allclose(single["ci_low"], single["index_value"]))
          and bool(np.allclose(single["ci_high"], single["index_value"])))
    again = transform.category_trends(panel, categories, n_boot=400, seed=11)
    check("едно и също зърно дава еднакви граници",
          with_ci.equals(again))

    print("Проверка 4: съвпадение с общия индекс при една категория")
    one = pd.Series("Обща кошница", index=panel.columns)
    combined = transform.category_trends(panel, one, n_boot=400, seed=11)
    overall = transform.basket_index(panel)
    overall_ci = transform.basket_index_ci(panel, n_boot=400, seed=11)
    check("стойностите възпроизвеждат basket_index",
          bool(np.allclose(combined["index_value"], overall["index_value"])))
    check("ивицата възпроизвежда basket_index_ci",
          bool(np.allclose(combined["ci_low"], overall_ci["ci_low"]))
          and bool(np.allclose(combined["ci_high"], overall_ci["ci_high"])))
    check("празен панел връща празна таблица без грешка",
          transform.category_trends(pd.DataFrame(), categories).empty)

    print("Проверка 5: фигура - графика на категория, ред и обща скала")
    order = ["Млечни и яйца", "Напитки", "Без категория"]
    probe = {}
    orig_save = charts._save

    def probing_save(fig, filename, output_dir=None):
        fig.canvas.draw()
        visible = [ax for ax in fig.axes if ax.get_visible()]
        probe["titles"] = [ax.get_title(loc="left") for ax in visible]
        probe["ylims"] = [tuple(np.round(ax.get_ylim(), 9)) for ax in visible]
        probe["hidden"] = len(fig.axes) - len(visible)
        legend = fig.axes[0].get_legend()
        probe["legend"] = [t.get_text() for t in legend.get_texts()] if legend else []
        return orig_save(fig, filename, output_dir)

    with tempfile.TemporaryDirectory() as tmp:
        charts._save = probing_save
        try:
            out_fig = charts.plot_category_trends(
                with_ci, overall, order=order,
                panel_notes={name: "контролна бележка" for name in order},
                title="Контролна динамика по категории",
                subtitle="Контролно подзаглавие.",
                note="Контролна бележка.",
                filename="control_category_trends.png",
                output_dir=Path(tmp),
                ncols=2,
            )
        finally:
            charts._save = orig_save

        check("файлът е създаден и не е празен",
              out_fig.exists() and out_fig.stat().st_size > 10_000)
        with open(out_fig, "rb") as fh:
            check("файлът е валиден PNG (подпис)", fh.read(8) == b"\x89PNG\r\n\x1a\n")
        check("по една графика на категория в зададения ред",
              probe.get("titles") == order)
        check("излишната клетка на мрежата е скрита",
              probe.get("hidden") == 1)
        check("всички графики имат обща вертикална скала",
              len(set(probe.get("ylims", []))) == 1)
        check("легендата обяснява линията, ивицата и общия индекс",
              probe.get("legend") == ["Индекс на категорията",
                                      "95% доверителен интервал", "Общ индекс"])

        keep = Path(tempfile.mkdtemp(prefix="check_category_trends_"))
        target = keep / out_fig.name
        target.write_bytes(out_fig.read_bytes())

    print(f"\nФигура за визуален преглед: {target}")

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
