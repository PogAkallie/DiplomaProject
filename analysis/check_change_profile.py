"""
check_change_profile.py
Проверочен скрипт за профила на ценовите промени
(transform.price_change_magnitudes, transform.change_distribution) и
за двете фигури, които го представят
(charts.plot_change_direction, charts.plot_change_distribution).

Дифузията отговаря на въпроса колко продукта се движат, но не и с
колко, а посоката на промяната в дялове става нечетима, когато
неподвижните продукти надхвърлят деветдесет и пет процента. Двата
показателя тук допълват картината, съответно с абсолютния брой по
посока и с размера на движението.

Проверките стъпват върху ръчна матрица с предварително известни
промени:
  - поскъпване с точно 7,5% и поевтиняване с точно 15%, които
    попадат в два различни интервала на разпределението;
  - неподвижен продукт, който не бива да участва в размерите;
  - продукт с празнина, който отпада само за засегнатата двойка
    седмици;
  - единична резка промяна, която трябва да попадне в отворения
    краен интервал, а не да разтегли скалата.

Фигурата за посоката се проверява по разположението на стълбиците.
Поскъпналите трябва да са над нулевата линия, поевтинелите под нея,
а всяка стълбица трябва да носи числов надпис, защото огледалното
разположение е същината на фигурата. Разпределението се проверява и
по границите на интервалите, от които фигурата строи надписите си.

Стартиране от корена на проекта:
    python analysis/check_change_profile.py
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

    panel = pd.DataFrame(
        index=pd.Index(w, name="week"),
        data={
            1: [4.00, 4.30, 4.30],      # поскъпване със 7,5%, после застой
            2: [5.00, 4.25, 4.25],      # поевтиняване с 15%, после застой
            3: [3.00, 3.00, 3.00],      # напълно неподвижен
            4: [2.00, np.nan, 2.00],    # празнина в средната седмица
            5: [1.00, 10.00, 10.00],    # резка промяна от 900%
        },
    )

    print("Проверка 1: размер на регистрираните промени")
    magnitudes = transform.price_change_magnitudes(panel)
    check("отчитат се само действително променените наблюдения",
          len(magnitudes) == 3)
    check("неподвижният продукт не участва",
          3 not in set(magnitudes["product_id"]))
    check("продуктът с празнина не участва в засегнатите двойки",
          4 not in set(magnitudes["product_id"]))
    up = magnitudes.loc[magnitudes["product_id"] == 1, "change_pct"].iloc[0]
    down = magnitudes.loc[magnitudes["product_id"] == 2, "change_pct"].iloc[0]
    check("поскъпването е изчислено като 7,5%", bool(np.isclose(up, 7.5)))
    check("поевтиняването е изчислено като минус 15%",
          bool(np.isclose(down, -15.0)))
    check("предходната и текущата цена са записани и двете",
          bool(np.isclose(magnitudes.loc[magnitudes["product_id"] == 1,
                                         "price_before"].iloc[0], 4.00)))
    check("празен панел връща празен резултат без грешка",
          transform.price_change_magnitudes(pd.DataFrame()).empty)

    print("Проверка 2: разпределение по интервали")
    distribution = transform.change_distribution(magnitudes)
    check("броят интервали е с два повече от границите",
          len(distribution) == 10)
    check("сборът на интервалите съвпада с броя промени",
          int(distribution["n"].sum()) == len(magnitudes))
    check("резката промяна попада в отворения горен интервал",
          int(distribution.iloc[-1]["n"]) == 1
          and distribution.iloc[-1]["label"].startswith("над"))
    check("посоката е изведена от границите на интервала",
          set(distribution["direction"]) == {"надолу", "нагоре"})
    check("поевтиняването с 15% попада в своя интервал",
          int(distribution.loc[distribution["label"] == "от -20% до -10%",
                               "n"].iloc[0]) == 1)
    check("поскъпването със 7,5% попада в своя интервал",
          int(distribution.loc[distribution["label"] == "от 5% до 10%",
                               "n"].iloc[0]) == 1)
    check("границите на интервалите съвпадат с надписите",
          float(distribution.iloc[1]["lower"]) == -20.0
          and float(distribution.iloc[1]["upper"]) == -10.0)
    check("двата крайни интервала са отворени (±безкрайност)",
          np.isinf(distribution.iloc[0]["lower"])
          and np.isinf(distribution.iloc[-1]["upper"]))
    check("дяловете на интервалите се събират до 1",
          bool(np.isclose(distribution["share"].sum(), 1.0)))

    print("Проверка 3: съгласуваност с дифузията")
    diffusion = transform.price_change_diffusion(panel)
    total_changes = int((diffusion["n_up"] + diffusion["n_down"]).sum())
    check("броят промени съвпада с този от дифузията",
          total_changes == len(magnitudes))
    check("сборът на трите посоки дава съпоставимите продукти",
          bool((diffusion["n_up"] + diffusion["n_down"]
                + diffusion["n_unchanged"] == diffusion["n_comparable"]).all()))

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)

        print("Проверка 4: фигура за посоката, огледално около нулата")
        layout = {}
        orig_save = charts._save

        def probing_direction(fig, filename, output_dir=None):
            fig.canvas.draw()
            layout["axes"] = len(fig.axes)
            ax = fig.axes[0]
            # Стълбиците са в реда на изчертаване: първо поскъпналите,
            # после поевтинелите. Височините им показват от коя страна
            # на нулевата линия стоят. Сравненията върху стойности на
            # numpy връщат собствен булев тип, затова резултатът се
            # преобразува изрично, преди да бъде сравнен по тъждественост.
            heights = [patch.get_height() for patch in ax.patches]
            n = len(diffusion)
            layout["up_above"] = bool(all(h >= 0 for h in heights[:n]))
            layout["down_below"] = bool(all(h <= 0 for h in heights[n:2 * n]))
            layout["up_values"] = [abs(h) for h in heights[:n]]
            layout["labels"] = len(ax.texts)
            legend = ax.get_legend()
            layout["legend_outside"] = not bool(
                ax.get_window_extent().overlaps(legend.get_window_extent()))
            return orig_save(fig, filename, output_dir)

        charts._save = probing_direction
        try:
            fig_direction = charts.plot_change_direction(
                diffusion,
                label_platform="Контролна платформа",
                title="Контролна посока на промяната",
                filename="control_change_direction.png",
                output_dir=tmp_dir,
            )
        finally:
            charts._save = orig_save

        check("фигурата има едно чертожно поле",
              layout.get("axes") == 1)
        check("поскъпналите са над нулевата линия",
              layout.get("up_above") is True)
        check("поевтинелите са под нулевата линия",
              layout.get("down_below") is True)
        check("височините на поскъпналите са броевете от дифузията",
              layout.get("up_values") == [float(v) for v in diffusion["n_up"]])
        check("всяка от двете стълбици на седмица носи числов надпис",
              layout.get("labels") == 2 * len(diffusion))
        check("легендата стои извън чертожното поле",
              layout.get("legend_outside") is True)
        check("файлът е валиден PNG (подпис)",
              fig_direction.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n")

        print("Проверка 5: фигура за разпределението")
        bars = {}

        def probing_distribution(fig, filename, output_dir=None):
            fig.canvas.draw()
            ax = fig.axes[0]
            bars["labels"] = [t.get_text() for t in ax.texts]
            bars["ticks"] = len([t for t in ax.get_xticklabels() if t.get_text()])
            return orig_save(fig, filename, output_dir)

        charts._save = probing_distribution
        try:
            fig_distribution = charts.plot_change_distribution(
                distribution,
                title="Контролно разпределение на промените",
                filename="control_change_distribution.png",
                output_dir=tmp_dir,
            )
        finally:
            charts._save = orig_save

        check("всеки интервал носи числов надпис с броя",
              len(bars.get("labels", [])) == len(distribution))
        check("надписите по хоризонталната ос са по един на интервал",
              bars.get("ticks") == len(distribution))
        check("файлът е валиден PNG (подпис)",
              fig_distribution.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n")

        keep = Path(tempfile.mkdtemp(prefix="check_change_"))
        for source in (fig_direction, fig_distribution):
            (keep / source.name).write_bytes(source.read_bytes())

    print(f"\nФигури за визуален преглед: {keep}")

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