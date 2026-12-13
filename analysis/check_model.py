"""
check_model.py
Проверочен скрипт за модела ARIMA на кошничния индекс (analysis/model.py)
и за фигурата с прогнозата (charts.plot_arima_forecast).

Модулът зависи от statsmodels. Проверките стъпват върху изкуствени
хронологични редове с известен произход, поради което правилният
отговор е ясен предварително:
  - случайно блуждаене с дрейф от 0,5 пункта седмично, за което
    изборът трябва да падне върху интегриран модел с дрейф, а
    оцененият дрейф трябва да е близо до 0,5;
  - кандидати с различен ред на диференциране, които изборът трябва
    да откаже, защото техните AICc не са съпоставими.
За модела ARIMA(0,1,0) с дрейф прогнозата има затворена форма. Средната
стойност е последното наблюдение плюс h пъти дрейфа, а ширината на
интервала расте пропорционално на корен квадратен от h. Проверката
сравнява изчислението на statsmodels с тази формула. Освен това се
проверяват преобразуването между скалата на индекса и логаритмичните
пунктове, редът на интервалите, наивната прогноза при обратната
проверка, отказът при прекалено къс ред или пропусната седмица,
възпроизводимостта и фигурата.

Стартиране от корена на проекта:
    python analysis/check_model.py
"""

import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from analysis import charts, model


CHECKS: list[tuple[str, bool]] = []
Z95 = 1.959963984540054        # квантил на стандартното нормално разпределение


def check(name: str, condition: bool) -> None:
    CHECKS.append((name, condition))
    print(f"  {'OK ' if condition else 'FAIL'}  {name}")


def as_index(y: np.ndarray, start: date = date(2025, 1, 6)) -> pd.DataFrame:
    """Ред в логаритмични пунктове като индекс с база 100 и седмични дати."""
    weeks = [start + timedelta(weeks=i) for i in range(len(y))]
    return pd.DataFrame({"index_value": model.log_points_to_index(y)},
                        index=pd.Index(weeks, name="week"))


def random_walk(n: int, drift: float, sigma: float, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return np.cumsum(np.r_[0.0, drift + rng.normal(0, sigma, n - 1)])


def ar1(n: int, phi: float, sigma: float, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    e = rng.normal(0, sigma, n)
    y = np.zeros(n)
    for t in range(1, n):
        y[t] = phi * y[t - 1] + e[t]
    return y


def main() -> int:
    print("Проверка 1: скала на моделиране и предварителни проверки")
    check("база 100 съответства на 0 логаритмични пункта",
          bool(np.isclose(model.index_to_log_points([100.0])[0], 0.0)))
    check("индекс 110 съответства на 100·ln(1,1) пункта",
          bool(np.isclose(model.index_to_log_points([110.0])[0], 100 * np.log(1.1))))
    values = np.array([95.0, 100.0, 100.25, 107.3])
    check("обратното преобразуване възстановява индекса",
          bool(np.allclose(model.log_points_to_index(model.index_to_log_points(values)),
                           values)))
    check("при 15 седмици сезонен модел не е възможен (нужни са 104)",
          model.seasonal_feasibility(15) == (False, 104))
    check("при 104 седмици сезонен модел вече е възможен",
          model.seasonal_feasibility(104) == (True, 104))
    specs = model.candidate_specs()
    check("кандидатите са 18 (9 × 2 тренда) и всички са с d = 1",
          len(specs) == 18 and len(set(specs)) == 18
          and all(o[1] == 1 for (o, t) in specs))
    check("без интегриране трендът е „n“ или „c“, а с интегриране „n“ или „t“",
          {t for (o, t) in model.candidate_specs(d=0)} == {"n", "c"}
          and {t for (o, t) in model.candidate_specs(d=1)} == {"n", "t"})

    check("наименованията на моделите са разбираеми",
          model.describe_model((0, 1, 0), "t") == "ARIMA(0,1,0) с дрейф"
          and model.describe_model((1, 0, 0), "c") == "ARIMA(1,0,0) с константа"
          and model.describe_model((0, 1, 1), "n") == "ARIMA(0,1,1)")

    print("Проверка 2: отказ при неподходящ ред")
    short = as_index(random_walk(model.MIN_OBSERVATIONS - 1, 0.1, 0.1, seed=1))
    check(f"ред с по-малко от {model.MIN_OBSERVATIONS} седмици не се моделира",
          model.fit_index_model(short) is None)
    gapped = as_index(random_walk(20, 0.1, 0.1, seed=1)).drop(
        index=date(2025, 1, 6) + timedelta(weeks=7))
    gap_refused = False
    try:
        model.fit_index_model(gapped)
    except ValueError:
        gap_refused = True
    check("пропусната седмица предизвиква явна грешка", gap_refused)

    print("Проверка 3: избор на модел")
    walk = random_walk(60, drift=0.5, sigma=0.2, seed=2)
    chosen = model.fit_index_model(as_index(walk))
    check("при случайно блуждаене с дрейф изборът е интегриран модел с дрейф",
          chosen is not None and chosen.order[1] == 1 and chosen.trend == "t")
    check("оцененият седмичен дрейф е близо до истинския (0,5 ± 0,1)",
          chosen is not None and abs(chosen.drift - 0.5) < 0.1)
    check("кандидатите са подредени по AICc",
          chosen is not None and chosen.selection["aicc"].is_monotonic_increasing)
    mixed_refused = False
    try:
        model.select_order(ar1(60, phi=0.5, sigma=0.3, seed=3),
                           specs=[((1, 0, 0), "c"), ((0, 1, 0), "n")])
    except ValueError:
        mixed_refused = True
    check("модели с различен ред на диференциране не се подреждат заедно по AICc",
          mixed_refused)


    print("Проверка 4: прогноза на ARIMA(0,1,0) с дрейф")
    fixed = model.fit_index_model(as_index(walk), order=(0, 1, 0), trend="t")
    fc = fixed.forecast
    h = np.arange(1, len(fc) + 1)
    sigma2 = float(fixed.params.loc["sigma2", "coef"])
    check("средната прогноза е последното наблюдение плюс h пъти дрейфа",
          bool(np.allclose(fc["mean_log"], walk[-1] + h * fixed.drift)))
    check("95% интервал е ± 1,96·√(h·σ²) в логаритмични пунктове",
          bool(np.allclose(fc["hi95_log"] - fc["mean_log"], Z95 * np.sqrt(h * sigma2)))
          and bool(np.allclose(fc["mean_log"] - fc["lo95_log"], Z95 * np.sqrt(h * sigma2))))
    width = (fc["hi95_log"] - fc["lo95_log"]).to_numpy()
    check("ширината на интервала расте пропорционално на √h",
          bool(np.allclose(width / width[0], np.sqrt(h))))
    check("интервалите са подредени: 95% ⊃ 80% ⊃ средна",
          bool(((fc["lo95"] < fc["lo80"]) & (fc["lo80"] < fc["mean"])
                & (fc["mean"] < fc["hi80"]) & (fc["hi80"] < fc["hi95"])).all()))
    check("прогнозата в скалата на индекса е обратното преобразуване",
          bool(np.allclose(fc["mean"], model.log_points_to_index(fc["mean_log"])))
          and bool(np.allclose(fc["hi95"], model.log_points_to_index(fc["hi95_log"]))))
    last_week = fixed.history.index[-1]
    check("седмиците на прогнозата продължават реда през 7 дни",
          list(fc.index) == [last_week + timedelta(weeks=int(k)) for k in h])
    check("годишният дрейф е (exp(52·дрейф/100) − 1)·100",
          bool(np.isclose(fixed.drift_annual, (np.exp(52 * fixed.drift / 100) - 1) * 100)))
    summary = fixed.summary()
    check("обобщението повтаря прогнозата за последната седмица",
          bool(np.isclose(summary["forecast_mean"], fc["mean"].iloc[-1]))
          and summary["model"] == "ARIMA(0,1,0) с дрейф"
          and summary["candidates"] == 1)
    again = model.fit_index_model(as_index(walk), order=(0, 1, 0), trend="t")
    check("повторната оценка дава същата прогноза",
          fc.equals(again.forecast))

    print("Проверка 5: обратна проверка срещу наивната прогноза")
    holdout = 4
    result = model.backtest(walk, (0, 1, 0), "n", holdout=holdout)
    actual = model.log_points_to_index(walk[-holdout:])
    naive = model.log_points_to_index(np.repeat(walk[-holdout - 1], holdout))
    check("грешката на наивната прогноза е средното абсолютно отклонение",
          bool(np.isclose(result["mae_naive"], np.mean(np.abs(naive - actual)))))
    check("случайно блуждаене без дрейф съвпада с наивната прогноза",
          bool(np.isclose(result["mae_model"], result["mae_naive"])))
    drift_result = model.backtest(walk, (0, 1, 0), "t", holdout=holdout)
    check("при ред с дрейф моделът с дрейф прогнозира по-точно от наивния",
          drift_result["mae_model"] < drift_result["mae_naive"])
    check("при твърде къса обучаваща част проверката не се извършва",
          np.isnan(model.backtest(walk[:6], (0, 1, 0), "n", holdout=4)["mae_model"]))

    print("Проверка 6: фигура — валиден PNG, легенда и надписи")
    probe = {}
    orig_save = charts._save

    def probing_save(fig, filename, output_dir=None):
        fig.canvas.draw()
        ax = fig.axes[0]
        legend = ax.get_legend()
        probe.setdefault("legends", []).append(
            [t.get_text() for t in legend.get_texts()] if legend else [])
        probe.setdefault("texts", []).append([t.get_text() for t in ax.texts])
        return orig_save(fig, filename, output_dir)

    reference = fixed
    plain = model.fit_index_model(as_index(walk), order=(0, 1, 0), trend="n")
    with tempfile.TemporaryDirectory() as tmp:
        charts._save = probing_save
        try:
            alone = charts.plot_arima_forecast(
                plain.history, plain.forecast, model_label=f"Прогноза, {plain.name}",
                title="Контролна прогноза", subtitle="Контролно подзаглавие.",
                note="Контролна бележка.", filename="control_arima.png",
                output_dir=Path(tmp))
            both = charts.plot_arima_forecast(
                plain.history, plain.forecast, model_label=f"Прогноза, {plain.name}",
                reference=reference.forecast,
                reference_label=f"Прогноза, {reference.name}",
                title="Контролна прогноза със сравнение",
                filename="control_arima_reference.png", output_dir=Path(tmp))
        finally:
            charts._save = orig_save

        for path in (alone, both):
            with open(path, "rb") as fh:
                valid = fh.read(8) == b"\x89PNG\r\n\x1a\n"
            check(f"{path.name}: файлът е валиден PNG", valid and path.stat().st_size > 10_000)
        legends = probe.get("legends", [[], []])
        check("без сравнителен модел легендата има 4 елемента",
              len(legends[0]) == 4 and "Прогноза, ARIMA(0,1,0)" in legends[0])
        check("със сравнителен модел легендата има 5 елемента",
              len(legends[1]) == 5 and "Прогноза, ARIMA(0,1,0) с дрейф" in legends[1])
        texts = probe.get("texts", [[]])[0]
        end = plain.forecast.iloc[-1]
        check("надписани са последното наблюдение, прогнозата и 95% граници",
              charts.fmt_number(plain.history["index_value"].iloc[-1], 2) in texts
              and charts.fmt_number(end["mean"], 2) in texts
              and charts.fmt_number(end["lo95"], 2) in texts
              and charts.fmt_number(end["hi95"], 2) in texts)

        keep = Path(tempfile.mkdtemp(prefix="check_model_"))
        target = keep / both.name
        target.write_bytes(both.read_bytes())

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
