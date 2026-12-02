"""скрипт за проверката на прогнозата (analysis/forecast_check.py).

Проверките стъпват върху изкуствени данни

Кошницата е построена върху седем седмици (пет до началото и две след
него) и седем продукта:
  A  2, 2, 2, 2, 2   | 2,2  2,2   през цялото време в кошницата
  B  -, 4, 4, 4, 5   | 5    -     липсва първата седмица (4 от 5 = 80%),
                                  базата е първата наблюдавана цена 4,
                                  липсва и в последната седмица
  C  1, 1, 1, 1, 1   | 0,8  1
  D  -, -, -, 3, 3   | 3    3     присъствие 40%, не е в кошницата
  E  -, -, -, -, -   | 7    7     появява се едва след началото
  F  1, 1, 3, 3, 3   | 3    3     скок три пъти до началото, изключен
  G  1, 1, 1, 1, 1   | 2,5  2,5   скок 2,5 пъти след началото, остава
                                  в кошницата, но се отчита отделно
Кошницата е A, B, C и G с базисни цени 2, 4, 1 и 1. На ръка:
  шеста седмица   100 . (1,1 . 1,25 . 0,8 . 2,5)^(1/4) = 100 . 2,75^(1/4)
  седма седмица   100 . (1,1 . 1 . 2,5)^(1/3)          = 100 . 2,75^(1/3)
  без G, шеста    100 . (1,1 . 1,25 . 0,8)^(1/3)       = 100 . 1,1^(1/3)

Частта за прогнозите вече използва същия ред като check_model.py При модела ARIMA(0,1,0) без дрейф прогнозата е
последната стойност, а при модела с дрейф е последната стойност плюс h
пъти дрейфа в логаритмични пунктове. Проверява се логиката на
сравнението, затова се използват само тези два модела, които се
оценяват надеждно на всяка платформа. Моделът ARIMA(0,1,1) участва в
изпълнението върху реалните данни.
"""

import sys
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from analysis import forecast_check, make_figures, model, transform


CHECKS: list[tuple[str, bool]] = []
NAN = np.nan


def check(name: str, condition: bool) -> None:
    CHECKS.append((name, condition))
    print(f"  {'OK ' if condition else 'FAIL'}  {name}")


def toy_matrix() -> tuple[pd.DataFrame, date]:
    weeks = [date(2026, 1, 5) + timedelta(weeks=i) for i in range(7)]
    data = {
        "A": [2, 2, 2, 2, 2, 2.2, 2.2],
        "B": [NAN, 4, 4, 4, 5, 5, NAN],
        "C": [1, 1, 1, 1, 1, 0.8, 1],
        "D": [NAN, NAN, NAN, 3, 3, 3, 3],
        "E": [NAN, NAN, NAN, NAN, NAN, 7, 7],
        "F": [1, 1, 3, 3, 3, 3, 3],
        "G": [1, 1, 1, 1, 1, 2.5, 2.5],
    }
    matrix = pd.DataFrame(data, index=pd.Index(weeks, name="week"), dtype=float)
    return matrix, weeks[4]


def random_walk(n: int, drift: float, sigma: float, seed: int) -> np.ndarray:
    """Частта за прогнозите от check_model.py."""
    rng = np.random.default_rng(seed)
    return np.cumsum(np.r_[0.0, drift + rng.normal(0, sigma, n - 1)])


def as_index(y: np.ndarray, start: date = date(2026, 1, 5)) -> pd.DataFrame:
    weeks = [start + timedelta(weeks=i) for i in range(len(y))]
    return pd.DataFrame({"index_value": model.log_points_to_index(y)},
                        index=pd.Index(weeks, name="week"))


def main() -> int:
    print("Кошница към началото на прогнозата")
    matrix, origin = toy_matrix()
    panel, excluded = forecast_check.origin_basket(matrix, origin)
    check("кошницата е A, B, C и G", list(panel.columns) == ["A", "B", "C", "G"])
    check("кошницата съдържа само седмиците до началото",
          panel.index[-1] == origin and len(panel) == 5)
    check("продуктът със скок до началото (F) е изключен",
          list(excluded["product_id"].unique()) == ["F"])
    check("прагът на панела е същият като във фигурите (80%)",
          forecast_check.PANEL_THRESHOLD == make_figures.PANEL_THRESHOLD == 0.8)
    try:
        forecast_check.origin_basket(matrix, origin + timedelta(days=1))
        refused = False
    except ValueError:
        refused = True
    check("начало без наблюдения предизвиква явна грешка", refused)

    print("Индекс на фиксираната кошница")
    ext = forecast_check.fixed_basket_index(panel, matrix)
    published = transform.basket_index(panel)
    check("до началото индексът съвпада точно с basket_index",
          np.allclose(ext.loc[~ext["after_origin"], "index_value"],
                      published["index_value"], rtol=0, atol=1e-12))
    w6, w7 = matrix.index[5], matrix.index[6]
    check("шеста седмица: 100 · 2,75^(1/4)",
          np.isclose(ext.loc[w6, "index_value"], 100 * 2.75 ** 0.25))
    check("седма седмица: 100 · 2,75^(1/3), без липсващия B",
          np.isclose(ext.loc[w7, "index_value"], 100 * 2.75 ** (1 / 3)))
    check("броят продукти е 4 и 3 след началото",
          ext.loc[w6, "products_used"] == 4 and ext.loc[w7, "products_used"] == 3)
    check("базата на B е първата му наблюдавана цена (4), а не 5",
          np.isclose(ext.loc[origin, "index_value"],
                     100 * (1 * 1.25 * 1 * 1) ** 0.25))
    check("новите продукти (E) не влизат в кошницата",
          "E" not in panel.columns and ext.loc[w6, "products_used"] == 4)
    one = forecast_check.fixed_basket_index(panel, matrix, weeks_after=1)
    check("weeks_after ограничава броя седмици след началото",
          int(one["after_origin"].sum()) == 1 and one.index[-1] == w6)
    check("отбелязани са седмиците след началото",
          list(ext["after_origin"]) == [False] * 5 + [True] * 2)

    print("Скокове след началото")
    jumps = forecast_check.jumps_after_origin(panel, matrix)
    check("отчетен е скокът на G в шестата седмица (2,5 пъти)",
          list(jumps["product_id"]) == ["G"] and jumps["week"].iloc[0] == w6
          and np.isclose(jumps["ratio"].iloc[0], 2.5))
    check("продуктът със скок остава в кошницата", "G" in panel.columns)
    reduced = forecast_check.fixed_basket_index(panel.drop(columns=["G"]), matrix)
    check("без G шестата седмица е 100 . 1,1^(1/3)",
          np.isclose(reduced.loc[w6, "index_value"], 100 * 1.1 ** (1 / 3)))

    print("Прогнози срещу действителни стойности")
    # Същият ред като в check_model.py (проверка 3), при който моделите
    # ARIMA(0,1,0) без дрейф и с дрейф се оценяват надеждно на всяка
    # платформа. Тук се проверява логиката на сравнението, а не изборът
    # на модел, затова се използват тези два модела.
    walk = random_walk(60, drift=0.5, sigma=0.2, seed=2)
    index = as_index(walk)
    specs = (((0, 1, 0), "n"), ((0, 1, 0), "t"))
    last = index["index_value"].iloc[-1]
    future = [index.index[-1] + timedelta(weeks=h) for h in range(1, 5)]
    actual_values = last + np.array([0.3, -0.2, 0.5, 0.1])
    actual = pd.DataFrame({"index_value": actual_values},
                          index=pd.Index(future, name="week"))
    table = forecast_check.forecast_evaluation(index, actual, specs=specs)
    check("по един ред за всеки модел и всяка от четирите седмици",
          len(table) == 8 and list(table["h"].iloc[:4]) == [1, 2, 3, 4])
    check("седмиците на прогнозата съвпадат с действителните",
          list(table["week"].iloc[:4]) == future)
    naive = table[table["trend"].eq("n")]
    check("ARIMA(0,1,0) прогнозира последната стойност за всяка седмица",
          np.allclose(naive["forecast"], last))
    check("грешката е прогноза минус действителна стойност",
          np.allclose(naive["error"], last - actual_values))
    drift = model.fit_index_model(index, horizon=4, order=(0, 1, 0), trend="t").drift
    expected = model.log_points_to_index(walk[-1] + drift * np.arange(1, 5))
    check("при модела с дрейф прогнозата е последната стойност плюс h пъти дрейфа",
          np.allclose(table[table["trend"].eq("t")]["forecast"], expected))
    check("отбелязано е дали действителната стойност е в 95% интервал",
          all(row["inside_95"] == (row["lo95"] <= row["actual"] <= row["hi95"])
              for _, row in table.iterrows()))
    summary = forecast_check.evaluation_summary(table)
    check("средната абсолютна грешка е средното на абсолютните грешки",
          np.isclose(summary.loc["ARIMA(0,1,0)", "mae"],
                     np.mean(np.abs(last - actual_values))))
    check("обобщението запазва реда на моделите",
          list(summary.index) == ["ARIMA(0,1,0)", "ARIMA(0,1,0) с дрейф"])
    shifted = actual.copy()
    shifted.index = [w + timedelta(weeks=1) for w in shifted.index]
    try:
        forecast_check.forecast_evaluation(index, shifted, specs=specs)
        refused = False
    except ValueError:
        refused = True
    check("несъвпадащи седмици предизвикват грешка", refused)
    try:
        forecast_check.forecast_evaluation(index, actual.iloc[:2], specs=specs, horizon=4)
        refused = False
    except ValueError:
        refused = True
    check("при по-малко действителни седмици от хоризонта има грешка", refused)
    check("сравняваните модели са три и всички са с d = 1",
          len(forecast_check.COMPARED_MODELS) == 3
          and all(order[1] == 1 for order, _ in forecast_check.COMPARED_MODELS))

    failed = [name for name, ok in CHECKS if not ok]
    print()
    print(f"{len(CHECKS) - len(failed)} от {len(CHECKS)} проверки са успешни.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
