"""
скрипт за последователната проверка на прогнозата

Проверките стъпват върху изкуствени данни с известен отговор.

Кошницата се проверява върху матрица от шестнадесет седмици. Краят на
периода е петнадесетата седмица, а кошницата се строи по първите
дванадесет (поне 10 от 12 седмици, 80%)
  A  2 през първите 12 седмици, после 2,2   в кошницата
  X  липсва в седмици 1 до 3                9 от 12, не е в кошницата,
                                            въпреки че има 12 от 15
  Y  има цена само в седмици 1 до 11        11 от 12, в кошницата,
                                            въпреки че има 11 от 15
  Z  има цена само в седмици 1 до 10        10 от 12, точно на прага
  W  има цена само в седмици 1 до 9         9 от 12, под прага
  L  скок от 1 на 3 в петата седмица        изключен до началото
  J  1 до 14-ата седмица, 3 в 15-ата        скок след началото, остава
  N  появява се в 13-ата седмица            нов продукт, не се добавя
В шестнадесетата седмица A е 100, но тази седмица е след края и не
трябва да се използва. Кошницата е A, Y, Z и J. На ръка:
  13-а и 14-а седмица  100 . (1,1 . 1)^(1/2) = 100 . 1,1^(1/2)
  15-а седмица         100 . (1,1 . 3)^(1/2) = 100 . 3,3^(1/2)
  без J, 15-а седмица  100 . 1,1             = 110

Прогнозите се проверяват върху същия ред като в check_model.py и
check_forecast_check.py, при който моделите без дрейф и с дрейф се оценяват надеждно на всяка платформа. 
Първата прогноза е от 57-ата седмица. Прогнозата на ARIMA(0,1,0) е последната известна стойност, а тази
на модела с дрейф е последната стойност плюс средното седмично
изменение в логаритмични пунктове, (y_k − y_1)/(k − 1). Моделът
ARIMA(0,1,1) участва в изпълнението върху реалните данни.
"""

import sys
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from analysis import forecast_check, model, transform


CHECKS: list[tuple[str, bool]] = []
NAN = np.nan


def check(name: str, condition: bool) -> None:
    CHECKS.append((name, condition))
    print(f"  {'OK ' if condition else 'FAIL'}  {name}")


def raises(func, *args, **kwargs) -> bool:
    #True, ако извикването предизвиква ValueError
    try:
        func(*args, **kwargs)
    except ValueError:
        return True
    return False


def toy_matrix() -> tuple[pd.DataFrame, date]:
    weeks = [date(2026, 1, 5) + timedelta(weeks=i) for i in range(16)]
    present = lambda first, last, value=1.0: [
        value if first <= w <= last else NAN for w in range(1, 17)]
    data = {
        "A": [2.0] * 12 + [2.2, 2.2, 2.2, 100.0],
        "X": present(4, 16, 3.0),
        "Y": present(1, 11, 4.0),
        "Z": present(1, 10, 5.0),
        "W": present(1, 9, 6.0),
        "L": [1.0] * 4 + [3.0] * 12,
        "J": [1.0] * 14 + [3.0, 3.0],
        "N": present(13, 16, 7.0),
    }
    matrix = pd.DataFrame(data, index=pd.Index(weeks, name="week"), dtype=float)
    return matrix, weeks[14]


def random_walk(n: int, drift: float, sigma: float, seed: int) -> np.ndarray:
    #Същият ред като в check_model.py
    rng = np.random.default_rng(seed)
    return np.cumsum(np.r_[0.0, drift + rng.normal(0, sigma, n - 1)])


def as_index(y: np.ndarray, start: date = date(2026, 1, 5)) -> pd.DataFrame:
    weeks = [start + timedelta(weeks=i) for i in range(len(y))]
    return pd.DataFrame({"index_value": model.log_points_to_index(y)},
                        index=pd.Index(weeks, name="week"))


def main() -> int:
    print("Настройки на проверката")
    check("кошницата и първата прогноза са по 12 седмици",
          forecast_check.DEFAULT_TRAIN_WEEKS == model.MIN_OBSERVATIONS == 12)
    check("краят на периода е 12.10.2026",
          forecast_check.DEFAULT_END == date(2026, 10, 12))
    check("наивната прогноза е ARIMA(0,1,0) без дрейф и е сред сравняваните модели",
          forecast_check.NAIVE_MODEL == ((0, 1, 0), "n")
          and forecast_check.NAIVE_MODEL in forecast_check.COMPARED_MODELS)

    print("Кошница по първите седмици")
    matrix, end = toy_matrix()
    panel, excluded, period = forecast_check.rolling_basket(matrix, end, 12)
    check("кошницата е A, Y, Z и J", list(panel.columns) == ["A", "Y", "Z", "J"])
    check("кошницата съдържа първите 12 седмици",
          len(panel) == 12 and panel.index[-1] == matrix.index[11])
    check("периодът свършва с 15-ата седмица, 16-ата не се използва",
          len(period) == 15 and period.index[-1] == end)
    check("продуктът със скок до началото (L) е изключен",
          list(excluded["product_id"].unique()) == ["L"])
    check("10 от 12 седмици са достатъчни (Z), 9 от 12 не са (W)",
          "Z" in panel.columns and "W" not in panel.columns)
    whole, _ = transform.balanced_panel(period, forecast_check.PANEL_THRESHOLD)
    check("X би влязъл в панел по 15 седмици, но не и в кошницата по 12",
          "X" in whole.columns and "X" not in panel.columns)
    check("Y е в кошницата по 12 седмици, но не и в панел по 15",
          "Y" in panel.columns and "Y" not in whole.columns)
    check("новият продукт (N) не влиза в кошницата", "N" not in panel.columns)

    index = forecast_check.fixed_basket_index(panel, period)
    w13, w14, w15 = period.index[12], period.index[13], period.index[14]
    check("индексът има 15 седмици, без седмицата след края",
          len(index) == 15 and index.index[-1] == end)
    check("до първото начало индексът съвпада с basket_index",
          np.allclose(index["index_value"].iloc[:12],
                      transform.basket_index(panel)["index_value"],
                      rtol=0, atol=1e-12))
    check("13-а и 14-а седмица: 100 . 1,1^(1/2)",
          np.isclose(index.loc[w13, "index_value"], 100 * 1.1 ** 0.5)
          and np.isclose(index.loc[w14, "index_value"], 100 * 1.1 ** 0.5))
    check("15-а седмица: 100 . 3,3^(1/2)",
          np.isclose(index.loc[w15, "index_value"], 100 * 3.3 ** 0.5))
    check("в 13-ата седмица участват само A и J",
          index.loc[w13, "products_used"] == 2)
    jumps = forecast_check.jumps_after_origin(panel, period)
    check("скокът на J в 15-ата седмица е отчетен, а J остава в кошницата",
          list(jumps["product_id"]) == ["J"] and jumps["week"].iloc[0] == w15
          and "J" in panel.columns)
    reduced = forecast_check.fixed_basket_index(panel.drop(columns=["J"]), period)
    check("без J 15-ата седмица е 110",
          np.isclose(reduced.loc[w15, "index_value"], 110.0))
    check("край без наблюдения предизвиква грешка",
          raises(forecast_check.rolling_basket, matrix, end + timedelta(days=1), 12))
    check("без седмица след първите train_weeks има грешка",
          raises(forecast_check.rolling_basket, matrix, end, 15))

    print("Прогнози за една седмица напред")
    walk = random_walk(60, drift=0.5, sigma=0.2, seed=2)
    series = as_index(walk)
    specs = (((0, 1, 0), "n"), ((0, 1, 0), "t"))
    table = forecast_check.rolling_evaluation(series, 57, specs=specs)
    naive = table[table["trend"].eq("n")].reset_index(drop=True)
    drift = table[table["trend"].eq("t")].reset_index(drop=True)
    check("по един ред за всяко от трите начала и всеки от двата модела",
          len(table) == 6 and list(naive["n_obs"]) == [57, 58, 59])
    check("началата са 57-ата, 58-ата и 59-ата седмица",
          list(naive["origin"]) == list(series.index[56:59]))
    check("всяка прогноза е за седмицата след своето начало",
          list(naive["week"]) == list(series.index[57:60])
          and set(table["h"]) == {1})
    check("действителните стойности са от 58-ата до 60-ата седмица",
          np.allclose(naive["actual"], series["index_value"].iloc[57:60]))
    check("ARIMA(0,1,0) прогнозира стойността от своето начало",
          np.allclose(naive["forecast"], series["index_value"].iloc[56:59]))
    expected = [model.log_points_to_index(walk[k - 1] + (walk[k - 1] - walk[0]) / (k - 1))
                for k in (57, 58, 59)]
    check("моделът с дрейф прогнозира последната стойност плюс средното изменение",
          np.allclose(drift["forecast"], expected, rtol=0, atol=1e-3))
    means = [(walk[k - 1] - walk[0]) / (k - 1) for k in (57, 58, 59)]
    check("оцененият дрейф е средното седмично изменение до началото",
          np.allclose(drift["drift"], means, rtol=0, atol=1e-4))
    check("при наивния модел няма дрейф и коефициент на плъзгаща се средна",
          naive["drift"].isna().all() and table["ma_theta"].isna().all())
    check("грешката е прогноза минус действителна стойност",
          np.allclose(table["error"], table["forecast"] - table["actual"]))
    check("отбелязано е дали действителната стойност е в 95% интервал",
          all(row["inside_95"] == (row["lo95"] <= row["actual"] <= row["hi95"])
              for _, row in table.iterrows()))
    changed = series.copy()
    changed.iloc[-1, 0] = changed.iloc[-1, 0] * 1.5
    later = forecast_check.rolling_evaluation(changed, 57, specs=specs)
    check("промяна в последната седмица не променя нито една прогноза",
          np.allclose(later["forecast"], table["forecast"]))
    check("тя променя само действителната стойност на последното начало",
          np.allclose(later["actual"].iloc[:4], table["actual"].iloc[:4])
          and not np.isclose(later["actual"].iloc[4], table["actual"].iloc[4]))
    check("под 12 обучаващи седмици има грешка",
          raises(forecast_check.rolling_evaluation, series.iloc[:15], 11, specs))
    check("без седмица за прогнозиране има грешка",
          raises(forecast_check.rolling_evaluation, series.iloc[:57], 57, specs))
    gap = series.drop(index=series.index[30])
    check("пропусната седмица предизвиква грешка",
          raises(forecast_check.rolling_evaluation, gap, 56, specs))

    print("Сравнение с наивната прогноза")
    names = ["ARIMA(0,1,0)", "ARIMA(0,1,1)", "ARIMA(0,1,0) с дрейф"]
    errors = {names[0]: [0.3, -0.1, 0.2], names[1]: [-0.1, 0.1, 0.1],
              names[2]: [0.4, 0.4, -0.4]}
    rows = [{"model": name, "h": 1, "error": e, "abs_error": abs(e),
             "inside_95": True} for name in names for e in errors[name]]
    summary = forecast_check.rolling_summary(pd.DataFrame(rows))
    check("средната абсолютна грешка е 0,2, 0,1 и 0,4",
          np.allclose(summary["mae"], [0.2, 0.1, 0.4]))
    check("отношението към наивната прогноза е 1, 0,5 и 2",
          np.allclose(summary["mae_vs_naive"], [1.0, 0.5, 2.0]))
    check("средната грешка запазва знака (0,1333, 0,0333 и 0,1333)",
          np.allclose(summary["mean_error"], [0.4 / 3, 0.1 / 3, 0.4 / 3]))
    check("обобщението запазва реда на моделите", list(summary.index) == names)
    check("без наивната прогноза в таблицата има грешка",
          raises(forecast_check.rolling_summary,
                 pd.DataFrame([r for r in rows if r["model"] != names[0]])))

    failed = [name for name, ok in CHECKS if not ok]
    print()
    print(f"{len(CHECKS) - len(failed)} от {len(CHECKS)} проверки са успешни.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
