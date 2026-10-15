"""
check_robustness.py
Проверочен скрипт за показателите, които правят резултатите
надеждни и проверими:
  - правилото за последното наблюдение в седмицата при
    промоционалния флаг и промоционалната цена
    (transform.weekly_promo_flags, transform.weekly_promo_prices);
  - изключването на продукти със сменена търговска единица
    (transform.exclude_unit_changes);
  - доверителния интервал на индекса (transform.basket_index_ci) и на
    категориите (transform.category_change с n_boot);
  - чувствителността на индекса към прага на панела
    (transform.index_sensitivity);
  - календара на събирането (transform.collection_calendar);
  - обобщението по продукт (transform.product_price_summary);
  - българския числов запис във фигурите (charts.fmt_number).

Проверките стъпват върху ръчно построени данни с предварително
известен резултат:
  - седмица с две извличания, при които промоцията присъства само в
    първото, трябва да остане без промоция, защото цената се взема от
    второто;
  - продукт, чиято цена се сменя между 7,39 и 0,37 евро (кутия срещу
    брой), трябва да бъде изключен, а продукт с поскъпване от 50%
    трябва да остане;
  - скок през пропусната седмица също трябва да бъде открит;
  - при еднакви ценови отношения на всички продукти доверителният
    интервал трябва да се свие до самата стойност на индекса, защото
    всяка повторна извадка дава едно и също;
  - едно и също зърно на генератора трябва да дава едни и същи
    граници, което прави фигурите възпроизводими.

Стартиране от корена на проекта:
    python analysis/check_robustness.py
"""

import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from analysis import charts, transform


CHECKS: list[tuple[str, bool]] = []


def check(name: str, condition: bool) -> None:
    CHECKS.append((name, condition))
    print(f"  {'OK ' if condition else 'FAIL'}  {name}")


def close(a: float, b: float, tol: float = 1e-9) -> bool:
    return abs(a - b) <= tol


def weeks(n: int) -> list[date]:
    return [date(2026, 3, 2) + timedelta(weeks=i) for i in range(n)]


def observations() -> pd.DataFrame:
    """
    Наблюдения във формата на data_access.load_price_observations.

    Продукт 1 е наблюдаван два пъти в седмицата от 2 март: в
    понеделник с промоция и в събота без промоция. Продукт 2 е
    наблюдаван веднъж седмично и е в промоция във втората седмица.
    """
    def ts(day: int, hour: int = 8) -> datetime:
        return datetime(2026, 3, day, hour, tzinfo=timezone.utc)

    rows = [
        # product_id, price_regular, price_discount, scraped_at
        (1, 2.00, 1.50, ts(2)),    # понеделник, с промоция
        (1, 2.00, None, ts(7)),    # събота, без промоция → последно
        (1, 2.00, 1.60, ts(9)),    # следващата седмица, с промоция
        (2, 4.00, None, ts(2)),
        (2, 4.00, 3.00, ts(9)),
    ]
    df = pd.DataFrame(rows, columns=["product_id", "price_regular",
                                     "price_discount", "scraped_at"])
    df["scraped_at"] = pd.to_datetime(df["scraped_at"], utc=True)
    df["is_promo"] = df["price_discount"].notna()
    df["name"] = df["product_id"].map({1: "Мляко", 2: "Кафе"})
    df["category"] = "Храни"
    df["source_site"] = "control"
    return df


def main() -> int:
    obs = observations()
    w0, w1 = date(2026, 3, 2), date(2026, 3, 9)

    print("Проверка 1: промоцията се взема от последното наблюдение")
    flags = transform.weekly_promo_flags(obs)
    check("матрицата е 2 седмици × 2 продукта", flags.shape == (2, 2))
    check("продукт 1 НЕ е в промоция в първата седмица (последното "
          "наблюдение е без промоция)", bool(flags.loc[w0, 1]) is False)
    check("продукт 1 е в промоция във втората седмица",
          bool(flags.loc[w1, 1]) is True)
    check("продукт 2 е в промоция само във втората седмица",
          [bool(flags.loc[w, 2]) for w in (w0, w1)] == [False, True])
    prices = transform.weekly_promo_prices(obs)
    check("промоционалната цена е от последното наблюдение (NaN в "
          "първата седмица на продукт 1)", bool(np.isnan(prices.loc[w0, 1])))
    check("промоционалната цена във втората седмица е 1,60",
          close(prices.loc[w1, 1], 1.60))
    weekly = transform.weekly_regular_prices(obs)
    check("флагът и цената описват едно и също наблюдение (броят "
          "седмични стойности съвпада)", int(flags.size) == len(weekly))

    print("Проверка 2: изключване на продукти със сменена единица")
    w = weeks(6)
    panel = pd.DataFrame(index=pd.Index(w, name="week"), data={
        10: [7.39, 0.37, 0.37, 7.39, 0.37, 0.37],     # кутия срещу брой
        11: [2.00, 2.00, 3.00, 3.00, 3.00, 3.00],     # +50%, реално
        12: [1.00, 1.00, np.nan, 3.10, 3.10, 3.10],   # скок през празнина
        13: [5.00, 5.00, 5.00, 5.00, 5.00, 5.00],     # без промяна
    })
    clean, report = transform.exclude_unit_changes(panel)
    check("изключени са точно продуктите 10 и 12",
          sorted(report["product_id"].unique()) == [10, 12])
    check("продуктът с поскъпване от 50% остава", 11 in clean.columns)
    check("неподвижният продукт остава", 13 in clean.columns)
    check("отчетът съдържа и трите скока на продукт 10",
          int((report["product_id"] == 10).sum()) == 3)
    jump = report[report["product_id"] == 12].iloc[0]
    check("скокът през празнина е сравнен с последната наблюдавана цена",
          close(jump["price_before"], 1.00) and close(jump["price_after"], 3.10))
    check("отношението в отчета е цена след / цена преди",
          close(jump["ratio"], 3.10))
    loose, _ = transform.exclude_unit_changes(panel, max_ratio=25)
    check("при граница 25 няма изключени продукти", loose.shape == panel.shape)
    raised = False
    try:
        transform.exclude_unit_changes(panel, max_ratio=1.0)
    except ValueError:
        raised = True
    check("граница, която не е по-голяма от 1, предизвиква ValueError", raised)
    empty_clean, empty_report = transform.exclude_unit_changes(pd.DataFrame())
    check("празен панел връща празен панел и празен отчет",
          empty_clean.empty and empty_report.empty)

    print("Проверка 3: доверителен интервал на индекса")
    same = pd.DataFrame(index=pd.Index(w[:3], name="week"),
                        data={p: [1.0, 1.1, 1.21] for p in range(20, 30)})
    idx = transform.basket_index(same)
    ci = transform.basket_index_ci(same, n_boot=200)
    check("при еднакви отношения интервалът се свива до стойността",
          np.allclose(ci["ci_low"], idx["index_value"])
          and np.allclose(ci["ci_high"], idx["index_value"]))
    check("в базовата седмица и двете граници са точно 100",
          close(ci["ci_low"].iloc[0], 100) and close(ci["ci_high"].iloc[0], 100))

    rng = np.random.default_rng(7)
    mixed = pd.DataFrame(index=pd.Index(w[:4], name="week"),
                         data={p: np.r_[2.0, 2.0 * rng.uniform(0.9, 1.1, 3)]
                               for p in range(40, 140)})
    point = transform.basket_index(mixed)["index_value"]
    first = transform.basket_index_ci(mixed, n_boot=500, seed=1)
    second = transform.basket_index_ci(mixed, n_boot=500, seed=1)
    check("интервалът съдържа точковата стойност във всяка седмица",
          bool(((first["ci_low"] <= point + 1e-9)
                & (point <= first["ci_high"] + 1e-9)).all()))
    check("едно и също зърно дава едни и същи граници",
          first.equals(second))
    check("по-високо доверително ниво дава по-широк интервал",
          bool((transform.basket_index_ci(mixed, n_boot=500, level=0.99, seed=1)
                .pipe(lambda d: d["ci_high"] - d["ci_low"])
                >= (first["ci_high"] - first["ci_low"]) - 1e-9).all()))
    check("празен панел връща празен интервал",
          transform.basket_index_ci(pd.DataFrame()).empty)

    print("Проверка 4: доверителен интервал по категории")
    categories = pd.Series({p: ("A" if p < 90 else "B") for p in mixed.columns})
    plain = transform.category_change(mixed, categories)
    with_ci = transform.category_change(mixed, categories, n_boot=500)
    check("без n_boot няма колони за интервала",
          "ci_low" not in plain.columns)
    check("с n_boot интервалът съдържа изменението на всяка категория",
          bool(((with_ci["ci_low"] <= with_ci["change_pct"] + 1e-9)
                & (with_ci["change_pct"] <= with_ci["ci_high"] + 1e-9)).all()))
    check("стойностите на изменението не зависят от интервала",
          np.allclose(plain["change_pct"], with_ci["change_pct"]))

    print("Проверка 5: чувствителност към прага на панела")
    matrix = panel.copy()
    matrix[14] = [np.nan, np.nan, np.nan, 2.0, 2.2, 2.2]   # присъствие 50%
    sensitivity = transform.index_sensitivity(matrix, thresholds=(0.5, 1.0))
    check("по един ред на праг", len(sensitivity) == 2)
    check("при праг 50% участва и късно появилият се продукт",
          int(sensitivity.iloc[0]["n_products"]) == 3)
    check("при праг 100% остават продуктите с пълно присъствие",
          int(sensitivity.iloc[1]["n_products"]) == 2)
    check("изключеният продукт със сменена единица се отчита",
          int(sensitivity.iloc[1]["n_excluded"]) == 1)
    expected = np.sqrt(1.5 * 1.0) * 100   # продукти 11 и 13 в последната седмица
    check("крайната стойност при праг 100% е геометричната средна на "
          "продуктите без сменена единица",
          close(sensitivity.iloc[1]["index_end"], expected))

    print("Проверка 6: календар на събирането")
    calendar = transform.collection_calendar(obs)
    check("първата седмица има два дни на извличане",
          int(calendar.loc[w0, "n_days"]) == 2)
    check("дните от седмицата са понеделник и събота",
          calendar.loc[w0, "weekdays"] == (0, 5))
    check("последният ден на първата седмица е 7 март",
          calendar.loc[w0, "last_day"] == date(2026, 3, 7))

    print("Проверка 7: обобщение по продукт")
    regular = pd.DataFrame({
        "product_id": [1, 1, 1, 2, 2, 2],
        "week": [w[0], w[1], w[2]] * 2,
        "price_regular": [2.0, 2.0, 2.2, 5.0, 5.0, 5.0],
    })
    promo = pd.DataFrame(index=pd.Index(w[:3], name="week"),
                         data={1: [np.nan, 1.5, np.nan], 2: [4.0, np.nan, 3.5]})
    summary = transform.product_price_summary(regular, promo)
    check("продукт 1 има една промяна на редовната цена",
          int(summary.loc[1, "n_changes"]) == 1)
    check("продукт 2 е в промоция в две седмици",
          int(summary.loc[2, "promo_weeks"]) == 2)
    check("отстъпката на продукт 2 е от 20% до 30%",
          close(summary.loc[2, "discount_min"], 20.0)
          and close(summary.loc[2, "discount_max"], 30.0))
    check("средната отстъпка на продукт 2 е 25%",
          close(summary.loc[2, "discount_mean"], 25.0))

    print("Проверка 8: български числов запис")
    nbsp = "\u00a0"
    check("десетична запетая: 100,26", charts.fmt_number(100.2572, 2) == "100,26")
    check("интервал между хилядите: 8 510",
          charts.fmt_number(8510) == f"8{nbsp}510")
    check("истински знак минус: −0,10",
          charts.fmt_number(-0.1, 2) == "\u22120,10")
    check("знак плюс и процент: +0,26%",
          charts.fmt_number(0.2572, 2, sign=True, percent=True) == "+0,26%")
    check("закръглена до нула стойност е без знак",
          charts.fmt_number(-0.001, 2, sign=True) == "0,00")
    check("дата с месец: 5 октомври 2026 г.",
          charts.fmt_date(date(2026, 10, 5)) == "5 октомври 2026 г.")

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
