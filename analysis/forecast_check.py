"""
forecast_check.py
Проверка на прогнозата на кошничния индекс спрямо действителните стойности.

Архитектурен контекст:
    products.db → data_access → transform → model → forecast_check → таблици

Модулът отговаря на въпроса колко точна е била прогнозата, направена към
определена дата, наричана по-долу начало на прогнозата. Той не променя
transform.py и model.py, а използва функциите им. Отделен е, защото
проверката е самостоятелна задача, която се изпълнява спрямо фиксирана
дата, а не е част от седмичното обновяване на фигурите в make_figures.py.

Методологични правила:
  1. Кошницата се определя само по данните до началото на прогнозата.
     Панелът се строи по същото правило като във фигурите (присъствие в
     поне 80% от седмиците), от него се изключват продуктите с
     неправдоподобен скок на цената, а базисната цена на всеки продукт е
     първата му наблюдавана цена. Така индексът до началото съвпада
     точно с публикувания.
  2. След началото съставът и базисните цени не се променят. За всяка
     следваща седмица се вземат цените на същите продукти. Продукт без
     цена през дадена седмица отпада само от нея, както в
     transform.basket_index. Нови продукти не се добавят.
  3. Правилото за неправдоподобен скок не се прилага повторно след
     началото, защото това би променило състава на кошницата. Скоковете
     в новите седмици се отчитат отделно и се изчислява индекс без
     засегнатите продукти, за да се види дали влияят на резултата.
  4. Прогнозите се изчисляват наново със същата функция
     model.fit_index_model върху индекса до началото, за всеки от трите
     модела с най-нисък AICc. Грешката е прогнозата минус действителната
     стойност, в пунктове на индекса. Моделът ARIMA(0,1,0) без дрейф
     прогнозира последната наблюдавана стойност, тоест съвпада с
     наивната прогноза „колкото тази седмица, толкова и следващата“.

Стартиране от корена на проекта:
    python analysis/forecast_check.py
    python analysis/forecast_check.py --source ebag --origin 2026-10-12 --horizon 4
"""

import argparse
import logging
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from analysis import data_access, model, transform
from analysis.charts import fmt_number
from analysis.make_figures import PANEL_THRESHOLD, RESULTS_DIR


log = logging.getLogger(__name__)

DEFAULT_SOURCE = "ebag"
DEFAULT_ORIGIN = date(2026, 10, 12)
DEFAULT_HORIZON = model.FORECAST_HORIZON

# Трите модела с най-нисък AICc в табл. 6.5. И трите са с d = 1, затова
# могат да се сравняват помежду си по AICc, а тук и по грешката на
# прогнозата за едни и същи седмици.
COMPARED_MODELS = (
    ((0, 1, 0), "n"),   # прогнозата е последната стойност (наивна)
    ((0, 1, 1), "n"),   # отчита и грешката на прогнозата от предходната седмица
    ((0, 1, 0), "t"),   # последната стойност плюс среден седмичен дрейф
)


# ---------------------------------------------------------------------------
# Кошница към началото на прогнозата
# ---------------------------------------------------------------------------

def origin_basket(matrix: pd.DataFrame, origin: date,
                  threshold: float = PANEL_THRESHOLD
                  ) -> tuple[pd.DataFrame, pd.DataFrame]:
    """
    Строи кошницата само по седмиците до началото на прогнозата.

    Връща (panel, excluded):
      panel     панелът седмици × продукти до началото включително, без
                продуктите с неправдоподобен скок
      excluded  отчетът на transform.exclude_unit_changes за изключените
                продукти

    Явна грешка се предизвиква, ако в матрицата няма наблюдения за
    седмицата на началото, защото тогава кошницата не би отговаряла на
    публикуваната.
    """
    before = matrix.loc[[week for week in matrix.index if week <= origin]]
    if before.empty or before.index[-1] != origin:
        raise ValueError(
            f"Няма наблюдения за седмицата от {origin}, затова кошницата "
            "към началото на прогнозата не може да бъде построена."
        )
    panel_raw, _ = transform.balanced_panel(before, threshold)
    panel, excluded = transform.exclude_unit_changes(panel_raw)
    return panel, excluded


def _prices_with_later_weeks(panel: pd.DataFrame, matrix: pd.DataFrame,
                             weeks_after: int | None) -> pd.DataFrame:
    """Цените на продуктите от кошницата до и след началото."""
    origin = panel.index[-1]
    after = matrix.loc[[week for week in matrix.index if week > origin]]
    after = after.reindex(columns=panel.columns)
    if weeks_after is not None:
        after = after.iloc[:weeks_after]
    return pd.concat([panel, after])


def fixed_basket_index(panel: pd.DataFrame, matrix: pd.DataFrame,
                       weeks_after: int | None = None) -> pd.DataFrame:
    """
    Индексът на Jevons за фиксираната кошница до и след началото.

    Параметри:
      panel        кошницата от origin_basket; последната ѝ седмица е
                   началото на прогнозата
      matrix       седмичната матрица на същата платформа, която
                   съдържа и седмиците след началото
      weeks_after  колко седмици след началото да се изчислят; None
                   означава всички налични

    Връща DataFrame, индексиран по седмица, с колони:
      index_value    стойност на индекса; базата е 100
      products_used  брой продукти от кошницата с цена през седмицата
      after_origin   True за седмиците след началото

    Базисната цена на всеки продукт е първата му стойност в panel,
    както в transform.basket_index, поради което до началото
    стойностите съвпадат точно с публикувания индекс.
    """
    prices = _prices_with_later_weeks(panel, matrix, weeks_after)
    if (prices <= 0).any().any():
        raise ValueError(
            "Цените съдържат нулеви или отрицателни стойности - "
            "индексът на Jevons изисква строго положителни стойности."
        )
    base = panel.apply(lambda s: s.dropna().iloc[0])
    relatives = prices.div(base, axis="columns")
    origin = panel.index[-1]
    return pd.DataFrame({
        "index_value": np.exp(np.log(relatives).mean(axis=1)) * 100,
        "products_used": relatives.notna().sum(axis=1),
        "after_origin": [week > origin for week in relatives.index],
    })


def jumps_after_origin(panel: pd.DataFrame, matrix: pd.DataFrame,
                       weeks_after: int | None = None,
                       max_ratio: float = transform.UNIT_CHANGE_RATIO
                       ) -> pd.DataFrame:
    """
    Неправдоподобните скокове на цената в кошницата след началото.

    Използва се същото правило като transform.exclude_unit_changes
    (изменение над max_ratio пъти спрямо последната наблюдавана цена).
    Кошницата вече е изчистена до началото, затова всички открити
    скокове са в новите седмици. Продуктите не се изключват, а само се
    отчитат.
    """
    prices = _prices_with_later_weeks(panel, matrix, weeks_after)
    _, report = transform.exclude_unit_changes(prices, max_ratio, quiet=True)
    origin = panel.index[-1]
    return report[report["week"] > origin].reset_index(drop=True)


# ---------------------------------------------------------------------------
# Сравнение на прогнозите с действителните стойности
# ---------------------------------------------------------------------------

def forecast_evaluation(index: pd.DataFrame, actual: pd.DataFrame,
                        specs=COMPARED_MODELS,
                        horizon: int | None = None) -> pd.DataFrame:
    """
    Прогнозите от началото срещу действителните стойности.

    Параметри:
      index    индексът до началото включително (седмица → index_value),
               върху който се оценяват моделите
      actual   действителните стойности след началото (седмица →
               index_value)
      specs    моделите като двойки (order, trend)
      horizon  брой седмици; по подразбиране всички от actual

    Връща по един ред за всеки модел и всяка седмица с колони model,
    order, trend, h, week, forecast, lo95, hi95, actual, error,
    abs_error и inside_95. Грешката е прогнозата минус действителната
    стойност, в пунктове на индекса.
    """
    horizon = len(actual) if horizon is None else horizon
    if horizon < 1 or len(actual) < horizon:
        raise ValueError(
            f"Нужни са поне {horizon} седмици с действителни стойности след "
            f"началото, а наличните са {len(actual)}."
        )
    rows = []
    for order, trend in specs:
        fitted = model.fit_index_model(index, horizon=horizon,
                                       order=order, trend=trend)
        forecast = fitted.forecast
        expected_weeks = list(actual.index[:horizon])
        if list(forecast.index) != expected_weeks:
            raise ValueError(
                "Седмиците на прогнозата не съвпадат с действителните. "
                "Вероятно след началото има пропусната седмица."
            )
        for h, (week, row) in enumerate(forecast.iterrows(), start=1):
            value = float(actual.loc[week, "index_value"])
            error = float(row["mean"]) - value
            rows.append({
                "model": fitted.name,
                "order": "({},{},{})".format(*order),
                "trend": trend,
                "h": h,
                "week": week,
                "forecast": float(row["mean"]),
                "lo95": float(row["lo95"]),
                "hi95": float(row["hi95"]),
                "actual": value,
                "error": error,
                "abs_error": abs(error),
                "inside_95": bool(row["lo95"] <= value <= row["hi95"]),
            })
    return pd.DataFrame(rows)


def evaluation_summary(table: pd.DataFrame) -> pd.DataFrame:
    """
    Обобщение по модел: средна абсолютна грешка (mae), средна грешка
    (mean_error, положителна при прогноза над действителната стойност),
    най-голяма абсолютна грешка и брой седмици в 95% интервал.
    Редът на моделите е същият като във входната таблица.
    """
    grouped = table.groupby("model", sort=False)
    return pd.DataFrame({
        "weeks": grouped["h"].count(),
        "mae": grouped["abs_error"].mean(),
        "mean_error": grouped["error"].mean(),
        "max_abs_error": grouped["abs_error"].max(),
        "inside_95": grouped["inside_95"].sum(),
    })


# ---------------------------------------------------------------------------
# Стартиране
# ---------------------------------------------------------------------------

def _save(table: pd.DataFrame, path: Path, keep_index: bool = True) -> Path:
    """Записва таблица във формата на make_figures (точка и запетая, десетична запетая)."""
    table.to_csv(path, sep=";", decimal=",", encoding="utf-8-sig",
                 float_format="%.4f", index=keep_index)
    return path


def run(source: str = DEFAULT_SOURCE, origin: date = DEFAULT_ORIGIN,
        horizon: int = DEFAULT_HORIZON, db_path: str | None = None,
        out_base: Path = RESULTS_DIR) -> dict:
    """
    Изпълнява цялата проверка и записва таблиците в
    analysis_results/forecast_check_<начало>/. Връща речник с
    резултатите, за да може да бъде използван и от други скриптове.
    """
    obs = data_access.load_price_observations(db_path=db_path, sources=[source])
    weekly = transform.weekly_regular_prices(obs)
    matrix = transform.weekly_price_matrix(weekly)

    panel, excluded = origin_basket(matrix, origin)
    published = transform.basket_index(panel)
    extended = fixed_basket_index(panel, matrix, horizon)

    # Самопроверка: до началото индексът трябва да е точно публикуваният.
    before = extended.loc[~extended["after_origin"], "index_value"]
    if not np.allclose(before.to_numpy(), published["index_value"].to_numpy(),
                       rtol=0, atol=1e-9):
        raise RuntimeError("Индексът до началото не съвпада с basket_index.")

    actual = extended.loc[extended["after_origin"], ["index_value"]]
    table = forecast_evaluation(published, actual, horizon=horizon)
    summary = evaluation_summary(table)

    jumps = jumps_after_origin(panel, matrix, horizon)
    names = transform.product_metadata(obs)["name"]
    jumps = jumps.assign(name=jumps["product_id"].map(names))
    if len(jumps):
        reduced = panel.drop(columns=jumps["product_id"].unique())
        extended["index_value_without_new_jumps"] = fixed_basket_index(
            reduced, matrix, horizon)["index_value"]

    out_dir = out_base / f"forecast_check_{origin.isoformat()}"
    out_dir.mkdir(parents=True, exist_ok=True)
    _save(extended, out_dir / f"{source}_fixed_basket_index.csv")
    _save(table, out_dir / f"{source}_forecast_check.csv", keep_index=False)
    _save(summary, out_dir / f"{source}_forecast_check_summary.csv")
    _save(jumps, out_dir / f"{source}_new_jumps.csv", keep_index=False)

    return {
        "source": source, "origin": origin, "horizon": horizon,
        "basket": panel.shape[1], "excluded": int(excluded["product_id"].nunique()),
        "extended": extended, "table": table, "summary": summary,
        "jumps": jumps, "out_dir": out_dir,
    }


def report(result: dict) -> str:
    """Кратък текстов отчет за конзолата."""
    ext, table, summary = result["extended"], result["table"], result["summary"]
    lines = [
        f"Проверка на прогнозата от {result['origin']:%d.%m.%Y} ({result['source']})",
        f"Кошница: {fmt_number(result['basket'])} продукта "
        f"(изключени със скок до началото: {result['excluded']})",
        f"Индекс в началото: {fmt_number(ext.loc[~ext['after_origin'], 'index_value'].iloc[-1], 4)}",
        "",
        "Действителен индекс след началото:",
    ]
    for week, row in ext[ext["after_origin"]].iterrows():
        extra = ""
        if "index_value_without_new_jumps" in ext.columns:
            extra = (f"  без новите скокове "
                     f"{fmt_number(row['index_value_without_new_jumps'], 4)}")
        lines.append(f"  {week:%d.%m.%Y}  {fmt_number(row['index_value'], 4)}  "
                     f"({fmt_number(row['products_used'])} продукта){extra}")
    lines += ["", "Прогнози и грешки (прогноза минус действителна стойност):"]
    for _, row in table.iterrows():
        lines.append(
            f"  {row['model']:<24} h={row['h']}  {row['week']:%d.%m}  "
            f"прогноза {fmt_number(row['forecast'], 4)}  "
            f"действителна {fmt_number(row['actual'], 4)}  "
            f"грешка {fmt_number(row['error'], 4, sign=True)}  "
            f"95% {fmt_number(row['lo95'], 2)}–{fmt_number(row['hi95'], 2)}"
            f"{'' if row['inside_95'] else '  ИЗВЪН'}")
    lines += ["", "Обобщение по модел:"]
    for name, row in summary.iterrows():
        lines.append(
            f"  {name:<24} MAE {fmt_number(row['mae'], 4)}  "
            f"средна грешка {fmt_number(row['mean_error'], 4, sign=True)}  "
            f"в 95% интервал {int(row['inside_95'])} от {int(row['weeks'])}")
    lines += ["", f"Нови неправдоподобни скокове след началото: "
                  f"{result['jumps']['product_id'].nunique()} продукта",
              f"Таблиците са записани в {result['out_dir']}"]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s [%(levelname)s] %(message)s")
    parser = argparse.ArgumentParser(
        description="Проверка на прогнозата на кошничния индекс.")
    parser.add_argument("--source", default=DEFAULT_SOURCE)
    parser.add_argument("--origin", default=DEFAULT_ORIGIN.isoformat(),
                        help="седмица на началото на прогнозата, ГГГГ-ММ-ДД (понеделник)")
    parser.add_argument("--horizon", type=int, default=DEFAULT_HORIZON)
    args = parser.parse_args(argv)

    result = run(source=args.source, origin=date.fromisoformat(args.origin),
                 horizon=args.horizon)
    print()
    print(report(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
