"""
check_chained_index.py
Проверочен скрипт за верижния кошничен индекс
(transform.assortment_continuity, transform.chained_basket_index) и
за неговата фигура (charts.plot_chained_basket_index).

Верижният индекс е отговорът на проекта за платформа с ротационен
асортимент, при която балансиран панел не съществува. Затова
проверките са построени върху ръчна матрица с предвидимо поведение:
  - два отрязъка с достатъчно припокриване, разделени от седмица без
    нито един общ продукт;
  - известно поскъпване от точно 10% в рамките на първия отрязък,
    така че стойността на индекса се знае предварително;
  - неподвижни цени във втория отрязък, при които индексът трябва да
    остане на 100;
  - изолирана седмица, която не образува отрязък и отпада;
  - връзка с припокриване под прага, която прекъсва веригата.

Втората част е цялостна: контролната база от check_data_access се
прекарва през целия поток и се сверява, че при пълно присъствие
верижният индекс съвпада с обикновения кошничен индекс. Съвпадението
е съществено, тъй като двата показателя трябва да дават един и същ
резултат винаги, когато съставът е стабилен, и да се разминават само
там, където обикновеният индекс е неизчислим.

Стартиране от корена на проекта:
    python analysis/check_chained_index.py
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
    w = weeks(6)

    # Ръчна матрица: продукти 1 и 2 покриват седмици 1–3, продукти 3
    # и 4 покриват седмици 5–6, а седмица 4 е празна за всички. Така
    # веригата задължително се къса между третата и петата седмица.
    matrix = pd.DataFrame(
        index=pd.Index(w, name="week"),
        data={
            1: [10.00, 11.00, 11.00, np.nan, np.nan, np.nan],
            2: [20.00, 22.00, 22.00, np.nan, np.nan, np.nan],
            3: [np.nan, np.nan, np.nan, np.nan, 5.00, 5.00],
            4: [np.nan, np.nan, np.nan, np.nan, 8.00, 8.00],
        },
    )

    print("Проверка 1: приемственост на асортимента")
    continuity = transform.assortment_continuity(matrix)
    check("първата седмица няма предходна и е с нула съпоставими",
          int(continuity.loc[w[0], "n_matched"]) == 0)
    check("втората седмица е изцяло продължение на първата",
          int(continuity.loc[w[1], "n_matched"]) == 2
          and continuity.loc[w[1], "share_matched"] == 1.0)
    check("петата седмица няма нито един общ продукт с предходната",
          int(continuity.loc[w[4], "n_matched"]) == 0)

    print("Проверка 2: верижен индекс върху ръчната матрица")
    chained = transform.chained_basket_index(matrix, min_overlap=2)
    check("празната седмица не образува отрязък и отпада",
          w[3] not in chained.index)
    check("изолираните седмици отпадат, остават 5 реда",
          len(chained) == 5)
    check("двата отрязъка са разпознати като различни",
          chained["segment"].nunique() == 2)
    check("първата седмица на всеки отрязък е с база 100",
          bool(np.isclose(chained.loc[w[0], "index_value"], 100.0))
          and bool(np.isclose(chained.loc[w[4], "index_value"], 100.0)))
    check("поскъпване с 10% на всички продукти дава индекс 110",
          bool(np.isclose(chained.loc[w[1], "index_value"], 110.0)))
    check("неподвижните цени задържат индекса на 110",
          bool(np.isclose(chained.loc[w[2], "index_value"], 110.0)))
    check("вторият отрязък започва отново от 100, а не от 110",
          bool(np.isclose(chained.loc[w[5], "index_value"], 100.0)))
    check("броят съпоставени продукти е записан за всяка връзка",
          int(chained.loc[w[1], "matched"]) == 2)

    print("Проверка 3: прагът за минимално припокриване")
    strict = transform.chained_basket_index(matrix, min_overlap=3)
    check("при праг над наличното припокриване не остава нито един отрязък",
          strict.empty)
    check("празна матрица връща празен резултат без грешка",
          transform.chained_basket_index(pd.DataFrame()).empty)

    print("Проверка 4: съвпадение с обикновения кошничен индекс")
    # При стабилен състав двата показателя трябва да са еднакви,
    # тъй като верижното умножение на отношенията между съседни
    # седмици възпроизвежда отношението спрямо базата.
    stable = matrix[[1, 2]].dropna()
    direct = transform.basket_index(stable)
    linked = transform.chained_basket_index(stable, min_overlap=2)
    check("верижният и обикновеният индекс съвпадат при стабилен състав",
          bool(np.allclose(direct["index_value"].to_numpy(),
                           linked["index_value"].to_numpy())))

    print("Проверка 5: цялостен поток върху контролната база")
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        db_path = tmp_dir / "control.db"
        build_control_db(str(db_path))

        obs = data_access.load_price_observations(db_path=str(db_path),
                                                  sources=["lidl"])
        weekly = transform.weekly_regular_prices(obs)
        control_matrix = transform.weekly_price_matrix(weekly)
        control_chained = transform.chained_basket_index(control_matrix,
                                                         min_overlap=2)
        check("контролната платформа дава един непрекъснат отрязък",
              control_chained["segment"].nunique() == 1)
        check("контролният индекс покрива всичките 8 седмици",
              len(control_chained) == control_matrix.shape[0])

        print("Проверка 6: фигура — валиден PNG и легенда извън полето")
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
            out_fig = charts.plot_chained_basket_index(
                control_chained,
                label="Контролна платформа",
                title="Контролен верижен кошничен индекс",
                filename="control_chained_index.png",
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

        persisted = tmp_dir / "control_chained_index.png"
        keep = Path(tempfile.mkdtemp(prefix="check_chained_"))
        target = keep / persisted.name
        target.write_bytes(persisted.read_bytes())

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