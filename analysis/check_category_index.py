"""
check_category_index.py
Проверочен скрипт за категорийната разбивка
(transform.leading_category, transform.category_index,
transform.category_change) и за нейната фигура
(charts.plot_category_change).

Разбивката отговаря на въпроса кои продуктови групи движат общия
индекс. Проверките стъпват върху ръчна матрица с известно поведение:
  - две категории с противоположни движения, чиито стойности се
    знаят предварително;
  - категория без движение, която трябва да остане точно на 100;
  - продукт без категория, който получава изрична стойност вместо
    да изчезне тихо;
  - водещото ниво се извлича правилно от пълния път през каталога;
  - обединяването на всички продукти в една категория възпроизвежда
    общия кошничен индекс.

Последното съвпадение е съществено. Категорийният индекс не е
самостоятелно изчисление, а разбивка на същия индекс на Jevons,
поради което при една единствена категория двата показателя трябва
да дават еднакъв резултат.

Стартиране от корена на проекта:
    python analysis/check_category_index.py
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
    w = weeks(3)

    # Продукти 1 и 2 са напитки и поскъпват с 10%, продукт 3 е млечен
    # и поевтинява с 20%, продукт 4 е без категория и не се движи.
    panel = pd.DataFrame(
        index=pd.Index(w, name="week"),
        data={
            1: [10.00, 10.00, 11.00],
            2: [20.00, 20.00, 22.00],
            3: [5.00, 5.00, 4.00],
            4: [8.00, 8.00, 8.00],
        },
    )
    meta = pd.DataFrame(
        index=pd.Index([1, 2, 3, 4], name="product_id"),
        data={
            "category": ["Напитки / Вино / Бяло вино",
                         "Напитки / Бира / Светла бира",
                         "Млечни и яйца / Кашкавал",
                         None],
        },
    )

    print("Проверка 1: извличане на водещото ниво на категорията")
    leading = transform.leading_category(meta)
    check("пълният път се свежда до първото си ниво",
          leading.loc[1] == "Напитки" and leading.loc[3] == "Млечни и яйца")
    check("двата продукта от различни подкатегории попадат в една група",
          leading.loc[1] == leading.loc[2])
    check("липсващата категория получава изрична стойност",
          leading.loc[4] == "Без категория")
    deeper = transform.leading_category(meta, depth=2)
    check("при две нива подкатегориите остават различими",
          deeper.loc[1] != deeper.loc[2])

    print("Проверка 2: категориен индекс")
    idx = transform.category_index(panel, leading)
    check("получават се три категории",
          idx.shape[1] == 3)
    check("първата седмица е база 100 за всяка категория",
          bool(np.allclose(idx.iloc[0].to_numpy(), 100.0)))
    check("напитките поскъпват точно с 10%",
          bool(np.isclose(idx.loc[w[2], "Напитки"], 110.0)))
    check("млечните поевтиняват точно с 20%",
          bool(np.isclose(idx.loc[w[2], "Млечни и яйца"], 80.0)))
    check("категорията без движение остава на 100",
          bool(np.isclose(idx.loc[w[2], "Без категория"], 100.0)))

    print("Проверка 3: съвпадение с общия кошничен индекс")
    single = pd.Series("Обща кошница", index=panel.columns)
    combined = transform.category_index(panel, single)
    overall = transform.basket_index(panel)
    check("при една категория разбивката възпроизвежда общия индекс",
          bool(np.allclose(combined.iloc[:, 0].to_numpy(),
                           overall["index_value"].to_numpy())))

    print("Проверка 4: обобщено изменение по категории")
    changes = transform.category_change(panel, leading)
    check("категориите са подредени по размера на изменението",
          list(changes.index) == ["Млечни и яйца", "Без категория", "Напитки"])
    check("броят продукти във всяка категория е верен",
          int(changes.loc["Напитки", "n_products"]) == 2
          and int(changes.loc["Млечни и яйца", "n_products"]) == 1)
    check("изменението в проценти отговаря на индекса",
          bool(np.isclose(changes.loc["Напитки", "change_pct"], 10.0))
          and bool(np.isclose(changes.loc["Млечни и яйца", "change_pct"], -20.0)))
    check("празен панел връща празна разбивка без грешка",
          transform.category_change(pd.DataFrame(), leading).empty)

    print("Проверка 5: фигура — валиден PNG и надписи за всяка категория")
    label_result = {}
    orig_save = charts._save

    def probing_save(fig, filename, output_dir=None):
        fig.canvas.draw()
        ax = fig.axes[0]
        label_result["values"] = [t.get_text() for t in ax.texts]
        label_result["ticks"] = [t.get_text() for t in ax.get_yticklabels()]
        return orig_save(fig, filename, output_dir)

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        charts._save = probing_save
        try:
            out_fig = charts.plot_category_change(
                changes,
                title="Контролна категорийна разбивка",
                filename="control_category_change.png",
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
        check("всяка категория носи числов надпис със стойността си",
              len(label_result.get("values", [])) == len(changes))
        check("надписът на всяка категория съдържа броя продукти",
              all("(" in t for t in label_result.get("ticks", [])))

        keep = Path(tempfile.mkdtemp(prefix="check_category_"))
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