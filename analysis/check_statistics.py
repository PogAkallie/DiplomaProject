"""
check_statistics.py
Проверочен скрипт за описателната статистика на цените
(transform.price_level_statistics, transform.price_variability,
transform.discount_depth) и за нейната фигура
(charts.plot_price_distribution).

Трите показателя отговарят на различни въпроси. Статистиката на
равнището описва колко струват продуктите в една седмица,
изменчивостта показва колко често и колко силно се променя цената на
всеки продукт спрямо самия него, а дълбочината на отстъпките описва
промоционалните седмици. Проверките стъпват върху ръчни данни, чиито
статистики се изчисляват на ръка:
  - минимумът, квартилите, медианата, средната, процентилите и
    стандартното отклонение на всяка категория съвпадат с ръчно
    изчислените стойности;
  - категорията с един продукт няма стандартно отклонение, защото
    разсейване от едно наблюдение не може да се измери;
  - празнината в наблюденията не се брои за промяна на цената;
  - отстъпката се изчислява спрямо редовната цена от същата седмица,
    а продукт извън панела не участва;
  - редът „Общо“ описва всички продукти заедно и винаги е последен.

Стартиране от корена на проекта:
    python analysis/check_statistics.py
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


def close(a, b, tol: float = 1e-9) -> bool:
    return bool(np.isclose(a, b, atol=tol, rtol=0))


def weeks(n: int) -> list[date]:
    return [date(2026, 3, 2) + timedelta(weeks=i) for i in range(n)]


def main() -> int:
    w = weeks(4)
    total = transform.TOTAL_LABEL

    # Продукти 1–4 са напитки, 5–6 млечни, 7 е без категория.
    categories = pd.Series(
        {1: "Напитки", 2: "Напитки", 3: "Напитки", 4: "Напитки",
         5: "Млечни и яйца", 6: "Млечни и яйца", 7: None},
        name="category",
    )

    # ------------------------------------------------------------------
    # Равнище на цените в една седмица
    # ------------------------------------------------------------------
    # В последната седмица напитките струват 1, 2, 3 и 4 евро, млечните
    # 10 и 20 евро, а продуктът без категория 5 евро. В предходната
    # седмица всички цени са двойно по-ниски, за да се провери изборът
    # на седмица.
    last_prices = {1: 1.0, 2: 2.0, 3: 3.0, 4: 4.0, 5: 10.0, 6: 20.0, 7: 5.0}
    weekly = pd.DataFrame(
        [{"product_id": pid, "week": w[0], "price_regular": price / 2}
         for pid, price in last_prices.items()]
        + [{"product_id": pid, "week": w[1], "price_regular": price}
           for pid, price in last_prices.items()]
    )

    print("Проверка 1: статистика на равнището по категории")
    stats = transform.price_level_statistics(weekly, categories)
    drinks = stats.loc["Напитки"]
    check("колоните са в договорения ред",
          list(stats.columns) == transform.LEVEL_COLUMNS)
    check("напитките: 4 продукта, минимум 1 и максимум 4",
          int(drinks["n_products"]) == 4 and close(drinks["min"], 1.0)
          and close(drinks["max"], 4.0))
    check("напитките: медиана и средна 2,5",
          close(drinks["median"], 2.5) and close(drinks["mean"], 2.5))
    check("напитките: квартили 1,75 и 3,25 (линейна интерполация)",
          close(drinks["q1"], 1.75) and close(drinks["q3"], 3.25))
    check("напитките: 5-и и 95-и процентил 1,15 и 3,85",
          close(drinks["p05"], 1.15) and close(drinks["p95"], 3.85))
    check("напитките: извадково стандартно отклонение √(5/3)",
          close(drinks["std"], np.sqrt(5 / 3)))
    check("млечните: медиана 15 и стандартно отклонение 5·√2",
          close(stats.loc["Млечни и яйца", "median"], 15.0)
          and close(stats.loc["Млечни и яйца", "std"], 5 * np.sqrt(2)))
    check("продуктът без категория получава изрична стойност",
          "Без категория" in stats.index)
    check("категория с един продукт няма стандартно отклонение",
          np.isnan(stats.loc["Без категория", "std"]))

    print("Проверка 2: ред „Общо“ и подредба")
    check("редът „Общо“ описва всички 7 продукта заедно",
          int(stats.loc[total, "n_products"]) == 7
          and close(stats.loc[total, "median"], 4.0)
          and close(stats.loc[total, "mean"], 45 / 7))
    check("категориите са подредени по медианата, а „Общо“ е последен",
          list(stats.index) == ["Млечни и яйца", "Без категория", "Напитки", total])
    check("при всеки ред минимум ≤ 5-и процентил ≤ q1 ≤ медиана ≤ q3 ≤ 95-и ≤ максимум",
          bool(((stats["min"] <= stats["p05"]) & (stats["p05"] <= stats["q1"])
                & (stats["q1"] <= stats["median"]) & (stats["median"] <= stats["q3"])
                & (stats["q3"] <= stats["p95"]) & (stats["p95"] <= stats["max"])).all()))

    print("Проверка 3: избор на седмицата")
    earlier = transform.price_level_statistics(weekly, categories, week=w[0])
    check("по подразбиране се описва последната седмица",
          close(stats.loc[total, "max"], 20.0))
    check("при изрично зададена седмица се описват нейните цени",
          close(earlier.loc[total, "max"], 10.0)
          and close(earlier.loc["Напитки", "median"], 1.25))
    check("празна таблица връща празна статистика без грешка",
          transform.price_level_statistics(weekly.iloc[0:0], categories).empty)

    # ------------------------------------------------------------------
    # Изменчивост на цената на всеки продукт във времето
    # ------------------------------------------------------------------
    # Продукт 1 е неподвижен; 2 сменя цената си веднъж; 3 има празнина
    # и една действителна промяна; 4 се мени всяка седмица (3 промени);
    # 5 и 6 са неподвижни; 7 има едно единствено наблюдение.
    panel = pd.DataFrame(
        index=pd.Index(w, name="week"),
        data={
            1: [1.0, 1.0, 1.0, 1.0],
            2: [2.0, 2.0, 2.2, 2.2],
            3: [3.0, np.nan, 3.0, 3.3],
            4: [4.0, 5.0, 4.0, 5.0],
            5: [10.0, 10.0, 10.0, 10.0],
            6: [20.0, 20.0, 20.0, 20.0],
            7: [5.0, np.nan, np.nan, np.nan],
        },
    )

    print("Проверка 4: изменчивост на цената")
    variability = transform.price_variability(panel, categories)
    drinks = variability.loc["Напитки"]
    cv = {pid: np.std(panel[pid].dropna(), ddof=1) / panel[pid].mean() * 100
          for pid in (2, 3, 4)}
    check("колоните са в договорения ред",
          list(variability.columns) == transform.VARIABILITY_COLUMNS)
    check("напитките: 3 от 4 продукта с промяна, неподвижни 25%",
          int(drinks["n_products"]) == 4 and int(drinks["n_changed"]) == 3
          and close(drinks["share_unchanged"], 0.25))
    check("празнината не се брои за промяна (средно 1,25 промени на продукт)",
          close(drinks["changes_mean"], 1.25))
    check("коефициентът на вариация на продукт 2 е 5,50%",
          close(cv[2], 5.4986, tol=1e-4))
    check("коефициентът на вариация е средната само на променените продукти",
          close(drinks["cv_changed"], np.mean([cv[2], cv[3], cv[4]])))
    check("категория без промени няма коефициент на вариация (не нула)",
          np.isnan(variability.loc["Млечни и яйца", "cv_changed"])
          and close(variability.loc["Млечни и яйца", "share_unchanged"], 1.0))
    check("продукт с едно наблюдение не участва",
          "Без категория" not in variability.index
          and int(variability.loc[total, "n_products"]) == 6)
    check("редът „Общо“: 3 от 6 продукта с промяна",
          int(variability.loc[total, "n_changed"]) == 3
          and close(variability.loc[total, "share_unchanged"], 0.5)
          and close(variability.loc[total, "changes_mean"], 5 / 6))
    check("подредба по дела на неподвижните, „Общо“ последен",
          list(variability.index) == ["Млечни и яйца", "Напитки", total])
    check("празен панел връща празна таблица без грешка",
          transform.price_variability(pd.DataFrame(), categories).empty)

    # ------------------------------------------------------------------
    # Дълбочина на отстъпките
    # ------------------------------------------------------------------
    # Продукт 1 е в промоция в седмица 2 (1,00 → 0,80, отстъпка 20%);
    # продукт 2 в седмица 3, когато редовната цена вече е 2,20
    # (2,20 → 1,65, отстъпка 25%); продукт 5 в седмици 1 и 3 (10% и
    # 20%). Продукт 9 е в промоция, но не е в панела, например защото
    # е изключен заради смяна на търговската единица.
    promo = pd.DataFrame(np.nan, index=pd.Index(w, name="week"), columns=[1, 2, 5, 9])
    promo.loc[w[1], 1] = 0.80
    promo.loc[w[2], 2] = 1.65
    promo.loc[w[0], 5] = 9.0
    promo.loc[w[2], 5] = 8.0
    promo.loc[w[1], 9] = 1.0

    print("Проверка 5: дълбочина на отстъпките")
    depth = transform.discount_depth(promo, panel, categories)
    check("колоните са в договорения ред",
          list(depth.columns) == transform.DISCOUNT_COLUMNS)
    check("отстъпката е спрямо редовната цена от същата седмица (25%, не 17,5%)",
          close(depth.loc["Напитки", "max"], 25.0))
    check("напитките: 2 наблюдения от 2 продукта, медиана 22,5%",
          int(depth.loc["Напитки", "n_obs"]) == 2
          and int(depth.loc["Напитки", "n_products"]) == 2
          and close(depth.loc["Напитки", "median"], 22.5))
    check("млечните: 2 наблюдения от 1 продукт, от 10% до 20%",
          int(depth.loc["Млечни и яйца", "n_obs"]) == 2
          and int(depth.loc["Млечни и яйца", "n_products"]) == 1
          and close(depth.loc["Млечни и яйца", "min"], 10.0)
          and close(depth.loc["Млечни и яйца", "max"], 20.0))
    check("продукт извън панела не участва (4 наблюдения общо, не 5)",
          int(depth.loc[total, "n_obs"]) == 4
          and int(depth.loc[total, "n_products"]) == 3)
    check("редът „Общо“: медиана 20% и средна 18,75%",
          close(depth.loc[total, "median"], 20.0)
          and close(depth.loc[total, "mean"], 18.75))
    check("подредба по медианата, „Общо“ последен",
          list(depth.index) == ["Напитки", "Млечни и яйца", total])
    check("без промоции се връща празна таблица без грешка",
          transform.discount_depth(promo.iloc[0:0], panel, categories).empty)

    # ------------------------------------------------------------------
    # Фигура
    # ------------------------------------------------------------------
    print("Проверка 6: фигура — валиден PNG, надписи и логаритмична скала")
    probe = {}
    orig_save = charts._save

    def probing_save(fig, filename, output_dir=None):
        fig.canvas.draw()
        ax = fig.axes[0]
        probe["ticks"] = [t.get_text() for t in ax.get_yticklabels()]
        probe["bold"] = [t.get_fontweight() for t in ax.get_yticklabels()]
        probe["texts"] = [t.get_text() for t in ax.texts]
        probe["xscale"] = ax.get_xscale()
        return orig_save(fig, filename, output_dir)

    with tempfile.TemporaryDirectory() as tmp:
        charts._save = probing_save
        try:
            out_fig = charts.plot_price_distribution(
                stats,
                title="Контролно разпределение на цените",
                subtitle="Контролно подзаглавие.",
                note="Контролна бележка.",
                total_label=total,
                filename="control_price_distribution.png",
                output_dir=Path(tmp),
            )
        finally:
            charts._save = orig_save

        check("файлът е създаден и не е празен",
              out_fig.exists() and out_fig.stat().st_size > 10_000)
        with open(out_fig, "rb") as fh:
            check("файлът е валиден PNG (подпис)", fh.read(8) == b"\x89PNG\r\n\x1a\n")
        ticks = probe.get("ticks", [])
        check("всеки ред носи наименованието и броя продукти",
              len(ticks) == len(stats) and all("(" in t for t in ticks))
        check("редът „Общо“ е най-долу и е с получер шрифт",
              bool(ticks) and ticks[0].startswith(total)
              and probe["bold"][0] == "bold")
        check("всеки ред носи надпис с медианната цена",
              probe.get("texts") == [charts.fmt_number(stats.loc[name, "median"], 2)
                                     for name in [total] + list(stats.index[:-1])[::-1]])
        check("хоризонталната скала е логаритмична", probe.get("xscale") == "log")

        keep = Path(tempfile.mkdtemp(prefix="check_statistics_"))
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
