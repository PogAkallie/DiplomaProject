"""
model.py
Моделиране на хронологичния ред на кошничния индекс с модел ARIMA.

Архитектурен контекст:
    products.db → data_access → transform → model → charts → фигури

Модулът получава готовия седмичен индекс от transform.basket_index и
описва динамиката му с авторегресионен интегриран модел с плъзгаща се
средна (ARIMA). Той е отделен от transform.py по две причини. Първо,
моделирането е самостоятелна отговорност, различна от привеждането на
данните към седмична решетка. Второ, само този модул зависи от
библиотеката statsmodels, поради което останалите аналитични модули и
техните проверки работят и без нея.

Методологични решения:
  1. Моделира се логаритъмът на индекса, изразен в процентни пунктове,
     y = 100 · ln(I / 100). При тази мярка разликата между две седмици
     е приблизително процентното изменение на индекса, а прогнозата се
     връща към скалата на индекса чрез обратната функция. Така
     интервалите на прогнозата остават положителни и несиметрични,
     както подобава на ценови индекс.
  2. Редът на диференциране d се задава предварително в константата
     DIFFERENCING_ORDER. Ценовият индекс няма постоянно равнище, към
     което да се връща, затова се моделират седмичните му изменения
     (d = 1). Освен това AICc е сравним само между модели, оценени
     върху едни и същи данни, а при различен ред d данните са
     различни. Редовете p и q не се задават на ръка, а се избират
     сред малък брой кандидати с този ред d по коригирания
     информационен критерий на Акаике (AICc). Корекцията е необходима,
     защото при петнадесет седмични наблюдения обикновеният критерий
     предпочита модели с твърде много параметри. Предимство имат
     моделите, чиито остатъци не показват автокорелация

  3. Сезонна компонента не се оценява, докато редът е по-къс от две
     пълни годишни вълни (2 × 52 седмици). Оценката на сезонност от
     по-малко данни би приписала на сезона всяко еднократно движение.
     Проверката е изрична (seasonal_feasibility), така че моделът ще
     може да бъде разширен, когато системата натрупа достатъчно данни.
  4. Точността на прогнозата се проверява върху последните седмици от
     реда (обратна проверка), като моделът се обучава без тях и
     прогнозата се сравнява с действителните стойности и с прогнозата,
     която приема, че индексът остава на текущото си равнище, тоест на
     последната си стойност (прогноза без изменение на индекса).
  5. Редът трябва да е без пропуснати седмици. Модел ARIMA предполага
     равни интервали между наблюденията и празнина би изкривила
     оценката, затова тя предизвиква явна грешка вместо тихо
     запълване.
"""

import logging
import warnings
from dataclasses import dataclass
from datetime import timedelta
from itertools import product

import numpy as np
import pandas as pd
from statsmodels.stats.diagnostic import acorr_ljungbox
from statsmodels.tools.sm_exceptions import ConvergenceWarning
from statsmodels.tsa.arima.model import ARIMA


log = logging.getLogger(__name__)

MIN_OBSERVATIONS = 12      # най-малко седмици, при които се оценява модел
DIFFERENCING_ORDER = 1     # ред на диференциране d, общ за всички кандидати
SEASONAL_PERIOD = 52       # седмици в годината
SEASONAL_CYCLES = 2        # пълни годишни вълни, нужни за сезонност
FORECAST_HORIZON = 4       # седмици напред
BACKTEST_HOLDOUT = 4       # последни седмици за обратната проверка
MAX_P = 2                  # най-висок авторегресионен ред
MAX_Q = 2                  # най-висок ред на плъзгащата се средна
LJUNG_BOX_ALPHA = 0.05     # ниво на значимост на теста за остатъците
LEVELS = (0.80, 0.95)      # доверителни нива на интервалите на прогнозата


# ---------------------------------------------------------------------------
# Скала на моделиране
# ---------------------------------------------------------------------------

def index_to_log_points(values) -> np.ndarray:
    """
    Индекс с база 100 към логаритмични процентни пунктове,
    y = 100 · ln(I / 100). Базата 100 съответства на 0.
    """
    return 100 * np.log(np.asarray(values, dtype=float) / 100)


def log_points_to_index(values) -> np.ndarray:
    """Обратното преобразуване, I = 100 · exp(y / 100)."""
    return 100 * np.exp(np.asarray(values, dtype=float) / 100)


# ---------------------------------------------------------------------------
# Предварителни проверки
# ---------------------------------------------------------------------------

def seasonal_feasibility(n_obs: int, period: int = SEASONAL_PERIOD,
                         cycles: int = SEASONAL_CYCLES) -> tuple[bool, int]:
    """
    Дали редът е достатъчно дълъг, за да се оцени сезонна компонента.

    Връща двойка (възможно, нужни_наблюдения). Сезонността на цените
    на храните е годишна, поради което за нея са нужни поне cycles
    пълни години седмични наблюдения. При по-малко данни сезонен модел
    би имал повече параметри, отколкото редът може да определи.
    """
    required = period * cycles
    return n_obs >= required, required


def _check_weekly_grid(weeks) -> None:
    """Явна грешка, ако между седмиците има пропуск или повторение."""
    days = pd.to_datetime(pd.Series(list(weeks)))
    steps = days.diff().dropna().dt.days
    if len(steps) and not (steps == 7).all():
        raise ValueError(
            "Индексът трябва да е без пропуснати седмици, защото моделът "
            "ARIMA предполага равни интервали между наблюденията."
        )


# ---------------------------------------------------------------------------
# Оценка на един модел
# ---------------------------------------------------------------------------

def _fit(y: np.ndarray, order: tuple[int, int, int], trend: str):
    """
    Оценява един модел и връща (резултат, сходимост).

    Предупрежденията на statsmodels се прихващат, за да не замърсяват
    журнала при обхождането на кандидатите. Модел, чиято оптимизация
    не е сходила, се отбелязва като несходим и не участва в избора.
    """
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        result = ARIMA(y, order=order, trend=trend).fit()
    retvals = getattr(result, "mle_retvals", None) or {}
    converged = bool(retvals.get("converged", True))
    if any(issubclass(w.category, ConvergenceWarning) for w in caught):
        converged = False
    return result, converged


def _ljung_box_p(result, order: tuple[int, int, int]) -> float:
    """
    p-стойност на теста на Люнг и Бокс за остатъците на модела.

    Първите d остатъка се изключват, защото при интегриран модел те
    отразяват началното условие, а не грешка на модела. Броят
    закъснения е една трета от остатъците, но не повече от четири, а
    степените на свобода се намаляват с броя оценени коефициенти p + q,
    когато закъсненията го позволяват.
    """
    p, d, q = order
    resid = np.asarray(result.resid, dtype=float)[d:]
    lags = max(1, min(4, len(resid) // 3))
    model_df = p + q if lags > p + q else 0
    try:
        table = acorr_ljungbox(resid, lags=[lags], model_df=model_df)
        value = float(table["lb_pvalue"].iloc[0])
    except (ValueError, np.linalg.LinAlgError):
        value = float("nan")
    return value


def candidate_specs(d: int = DIFFERENCING_ORDER, max_p: int = MAX_P,
                    max_q: int = MAX_Q) -> list[tuple]:
    """
    Кандидатите за избор на модел, по двойки (order, trend).

    Всички кандидати имат един и същ ред на диференциране d. При d = 0
    моделът се оценява върху стойностите на реда, а при d = 1 върху
    седмичните му изменения, поради което AICc на модели с различен
    ред d не може да бъде сравняван. Затова d не се избира по AICc, а
    се задава предварително в DIFFERENCING_ORDER.


    При d = 0 редът се приема за стационарен около константа („c“) или
    около нулата („n“). При d = 1 се моделират седмичните изменения със
    или без постоянен дрейф („t“ и „n“). statsmodels изисква при d = 1
    детерминираната компонента да е от първи ред, тъй като константата
    би изчезнала при диференцирането, затова там дрейфът се задава като
    линеен тренд в нивото.
    """
    specs = []
    trends = ("n", "c") if d == 0 else ("n", "t")
    for p, q, trend in product(range(max_p + 1), range(max_q + 1), trends):
        specs.append(((p, d, q), trend))
    return specs


def select_order(y: np.ndarray, specs: list[tuple] | None = None) -> pd.DataFrame:
    """
    Оценява кандидатите и ги подрежда по AICc.

    По подразбиране кандидатите са тези от candidate_specs()- моделите с ред на диференциране DIFFERENCING_ORDER. Кандидати с
    различни стойности на d не се приемат, защото AICc им е изчислен върху различни данни.

    Връща DataFrame с колони order, trend, n_params, aic, aicc, bic,
    ljung_box_p и residual_ok (остатъците не показват автокорелация при
    ниво LJUNG_BOX_ALPHA). Включват се само сходимите модели с крайни
    стойности на критериите. Подредбата е по aicc във възходящ ред, а
    при равенство печели моделът с по-малко параметри.
    """
    specs = specs or candidate_specs()
    if len({order[1] for order, _ in specs}) > 1:
        raise ValueError(
            "Критерият AICc сравнява само модели с еднакъв ред на диференциране, а кандидатите имат различни стойности на d."
        )
    rows = []
    for order, trend in specs:
        try:
            result, converged = _fit(y, order, trend)
        except (ValueError, np.linalg.LinAlgError) as exc:
            log.debug("Кандидатът %s/%s е пропуснат: %s", order, trend, exc)
            continue
        if not converged or not np.isfinite(result.aicc):
            continue
        lb_p = _ljung_box_p(result, order)
        rows.append({
            "order": order,
            "trend": trend,
            "n_params": len(result.params),
            "aic": float(result.aic),
            "aicc": float(result.aicc),
            "bic": float(result.bic),
            "ljung_box_p": lb_p,
            "residual_ok": bool(np.isnan(lb_p) or lb_p > LJUNG_BOX_ALPHA),
        })
    columns = ["order", "trend", "n_params", "aic", "aicc", "bic",
               "ljung_box_p", "residual_ok"]
    table = pd.DataFrame(rows, columns=columns)
    if table.empty:
        return table
    return table.sort_values(["aicc", "n_params"], kind="stable").reset_index(drop=True)


def choose_model(selection: pd.DataFrame) -> tuple[tuple, str]:
    """
    Моделът с най-нисък AICc сред тези с некорелирани остатъци. Ако
    нито един не минава теста, се взема моделът с най-нисък AICc
    изобщо, а журналът отбелязва това.
    """
    if selection.empty:
        raise ValueError("Нито един кандидат не е оценен успешно.")
    passing = selection[selection["residual_ok"]]
    if passing.empty:
        log.warning("Остатъците на всички кандидати показват автокорелация, "
                    "избран е моделът с най-нисък AICc.")
        best = selection.iloc[0]
    else:
        best = passing.iloc[0]
    return tuple(best["order"]), str(best["trend"])


def describe_model(order: tuple[int, int, int], trend: str) -> str:
    """Кратко наименование на модела за надписите, например „ARIMA(0,1,0) с дрейф“."""
    p, d, q = order
    name = f"ARIMA({p},{d},{q})"
    if trend == "t" and d == 1:
        return f"{name} с дрейф"
    if trend == "c":
        return f"{name} с константа"
    return name


# ---------------------------------------------------------------------------
# Прогноза и обратна проверка
# ---------------------------------------------------------------------------

def _forecast_table(result, last_week, steps: int,
                    levels=LEVELS) -> pd.DataFrame:
    """
    Прогноза за steps седмици с интервали за всяко ниво от levels.

    Колоните mean, lo80, hi80, lo95, hi95 са в скалата на индекса, а
    колоните с наставка _log са в логаритмичните пунктове, в които е
    оценен моделът. Седмиците продължават хронологичния ред със стъпка
    от седем дни след последната наблюдавана седмица.
    """
    forecast = result.get_forecast(steps=steps)
    mean_log = np.asarray(forecast.predicted_mean, dtype=float)
    start = pd.Timestamp(last_week)
    weeks = [(start + timedelta(days=7 * (h + 1))).date() for h in range(steps)]
    table = pd.DataFrame({"mean_log": mean_log}, index=pd.Index(weeks, name="week"))
    for level in levels:
        bounds = np.asarray(forecast.conf_int(alpha=1 - level), dtype=float)
        tag = f"{int(round(level * 100))}"
        table[f"lo{tag}_log"] = bounds[:, 0]
        table[f"hi{tag}_log"] = bounds[:, 1]
    for column in [c for c in table.columns if c.endswith("_log")]:
        table[column.removesuffix("_log")] = log_points_to_index(table[column])
    ordered = ["mean"] + [f"{side}{int(round(lv * 100))}" for lv in levels
                          for side in ("lo", "hi")]
    return table[ordered + [f"{c}_log" for c in ordered]]


def backtest(y: np.ndarray, order: tuple, trend: str,
             holdout: int = BACKTEST_HOLDOUT) -> dict:
    """
    Обратна проверка на прогнозата върху последните holdout седмици.

    Моделът със същия ред се обучава без последните седмици, прогнозира
    ги и прогнозата се сравнява с действителните стойности. За
    сравнение се изчислява и грешката на прогнозата без изменение на
    индекса, според която той остава на последната обучаваща стойност.
    Грешките са средни абсолютни отклонения в пунктове на индекса.

    Проверката оценява само точността на прогнозата. Редът на модела е
    избран по целия хронологичен ред, поради което тя не е напълно
    независима от последните седмици и резултатът трябва да се чете
    като ориентир, а не като строга оценка.
    """
    empty = {"holdout": holdout, "mae_model": float("nan"),
             "mae_naive": float("nan")}
    if holdout < 1 or len(y) - holdout < 3:
        return empty
    train, test = y[:-holdout], y[-holdout:]
    try:
        result, converged = _fit(train, order, trend)
    except (ValueError, np.linalg.LinAlgError):
        return empty
    if not converged:
        return empty
    predicted = np.asarray(result.get_forecast(steps=holdout).predicted_mean,
                           dtype=float)
    actual_idx = log_points_to_index(test)
    model_idx = log_points_to_index(predicted)
    naive_idx = log_points_to_index(np.repeat(train[-1], holdout))
    return {
        "holdout": holdout,
        "mae_model": float(np.mean(np.abs(model_idx - actual_idx))),
        "mae_naive": float(np.mean(np.abs(naive_idx - actual_idx))),
    }


# ---------------------------------------------------------------------------
# Цялостен модел на индекса
# ---------------------------------------------------------------------------

@dataclass
class IndexModel:
    """Резултатът от моделирането на един кошничен индекс."""
    order: tuple
    trend: str
    n_obs: int
    selection: pd.DataFrame
    params: pd.DataFrame
    history: pd.DataFrame
    forecast: pd.DataFrame
    backtest: dict
    ljung_box_p: float
    seasonal_possible: bool
    seasonal_required: int

    @property
    def name(self) -> str:
        return describe_model(self.order, self.trend)

    @property
    def drift(self) -> float:
        """
        Седмичният дрейф в логаритмични пунктове, ако моделът има такъв.
        При ARIMA(p,1,q) с линеен тренд коефициентът на тренда е
        средното седмично изменение на индекса.
        """
        if self.trend == "t" and self.order[1] == 1 and "x1" in self.params.index:
            return float(self.params.loc["x1", "coef"])
        return float("nan")

    @property
    def drift_annual(self) -> float:
        """Дрейфът, приведен към година (52 седмици), в проценти."""
        return float((np.exp(self.drift * 52 / 100) - 1) * 100) \
            if np.isfinite(self.drift) else float("nan")

    def _param(self, name: str, column: str) -> float:
        """Стойност от таблицата на коефициентите или NaN, ако липсва."""
        if name in self.params.index:
            return float(self.params.loc[name, column])
        return float("nan")

    def summary(self) -> dict:
        """
        Обобщение на модела в един ред за таблицата до фигурата. Така
        всяко число от подзаглавието и бележката може да бъде проверено.

        Полетата са наименованието и реда на модела, броят наблюдения и
        оценени кандидати, AICc, p-стойността на теста на Люнг и Бокс,
        дрейфът с грешката и значимостта му, дисперсията на остатъците,
        резултатът от обратната проверка, възможността за сезонен модел
        и прогнозата за последната седмица от хоризонта.
        """
        chosen = self.selection.apply(
            lambda row: tuple(row["order"]) == tuple(self.order)
            and row["trend"] == self.trend, axis=1)
        last = self.forecast.iloc[-1]
        return {
            "model": self.name,
            "n_obs": self.n_obs,
            "candidates": len(self.selection),
            "aicc": float(self.selection.loc[chosen, "aicc"].iloc[0]),
            "ljung_box_p": self.ljung_box_p,
            "drift_weekly": self.drift,
            "drift_std_err": self._param("x1", "std_err"),
            "drift_p_value": self._param("x1", "p_value"),
            "drift_annual_pct": self.drift_annual,
            "sigma2": self._param("sigma2", "coef"),
            "backtest_weeks": self.backtest["holdout"],
            "backtest_mae_model": self.backtest["mae_model"],
            "backtest_mae_naive": self.backtest["mae_naive"],
            "seasonal_possible": self.seasonal_possible,
            "seasonal_required_obs": self.seasonal_required,
            "forecast_week": self.forecast.index[-1],
            "forecast_mean": float(last["mean"]),
            "forecast_lo95": float(last["lo95"]),
            "forecast_hi95": float(last["hi95"]),
        }


def fit_index_model(
    index: pd.DataFrame,
    horizon: int = FORECAST_HORIZON,
    holdout: int = BACKTEST_HOLDOUT,
    order: tuple | None = None,
    trend: str | None = None,
    min_obs: int = MIN_OBSERVATIONS,
) -> IndexModel | None:
    """
    Избира, оценява и проверява модел ARIMA за кошничен индекс.

    Параметри:
      index    резултатът от transform.basket_index (седмица →
               index_value) за ЕДНА платформа, без пропуснати седмици
      horizon  брой седмици за прогнозата
      holdout  брой последни седмици за обратната проверка
      order,   ако са подадени, изборът се пропуска и се оценява точно
      trend    този модел. Използва се в проверките, където отговорът
               е известен предварително.
      min_obs  най-малкият брой седмици, при който се оценява модел

    Връща IndexModel или None, когато редът е по-къс от min_obs. Тогава
    журналът съобщава причината, а фигурата не се създава, вместо да се
    показва модел, който данните не могат да подкрепят.
    """
    if index.empty or len(index) < min_obs:
        log.warning(
            "Моделът ARIMA не е оценен: редът има %d седмици при минимум %d.",
            len(index), min_obs,
        )
        return None
    _check_weekly_grid(index.index)

    y = index_to_log_points(index["index_value"].to_numpy(dtype=float))
    if order is None or trend is None:
        selection = select_order(y)
        order, trend = choose_model(selection)
    else:
        selection = select_order(y, specs=[(tuple(order), trend)])
        order = tuple(order)
        if selection.empty:
            raise ValueError(f"Моделът {order}/{trend} не може да бъде оценен.")

    result, _ = _fit(y, order, trend)
    params = pd.DataFrame({
        "coef": np.asarray(result.params, dtype=float),
        "std_err": np.asarray(result.bse, dtype=float),
        "p_value": np.asarray(result.pvalues, dtype=float),
    }, index=pd.Index(result.param_names, name="param"))

    history = pd.DataFrame({
        "index_value": index["index_value"].to_numpy(dtype=float),
        "log_points": y,
    }, index=pd.Index(list(index.index), name="week"))

    possible, required = seasonal_feasibility(len(y))
    model = IndexModel(
        order=order,
        trend=trend,
        n_obs=len(y),
        selection=selection,
        params=params,
        history=history,
        forecast=_forecast_table(result, index.index[-1], horizon),
        backtest=backtest(y, order, trend, holdout),
        ljung_box_p=_ljung_box_p(result, order),
        seasonal_possible=possible,
        seasonal_required=required,
    )
    log.info(
        "Модел %s върху %d седмици; прогноза за %s: %.2f (95%%: %.2f–%.2f); "
        "обратна проверка MAE %.3f срещу %.3f за прогнозата без изменение "
        "на индекса.",
        model.name, model.n_obs, model.forecast.index[-1],
        model.forecast["mean"].iloc[-1], model.forecast["lo95"].iloc[-1],
        model.forecast["hi95"].iloc[-1], model.backtest["mae_model"],
        model.backtest["mae_naive"],
    )
    return model
