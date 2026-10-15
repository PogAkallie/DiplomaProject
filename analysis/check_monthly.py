"""
check_monthly.py
Проверочен скрипт за сравнението с официалната статистика
(transform.monthly_index_change, transform.annualized_change,
data_access.load_official_inflation) и за неговата фигура
(charts.plot_monthly_comparison).

Сравнението с НСИ изисква седмичният индекс да се приведе към месеци
по същия принцип, по който НСИ изчислява месечното изменение, тоест
като отношение на средните стойности в два последователни месеца.
Проверките стъпват върху ръчно подбрани седмични стойности, при които
отговорът се изчислява на ръка:
  - месецът на седмицата се определя от датата на извличането, а не
    от понеделника на седмицата;
  - непълен месец (с по-малко от три седмични стойности) не се
    сравнява, нито пък месец, след който има пропуснат месец, нито
    последният месец, докато не е приключил;
  - изменението, приведено към година, зависи от изминалите седмици
    по дати, а не от броя на редовете.
Освен това цялата верига се проверява върху контролна база със
схемата на проекта, където изменението се изчислява аналитично, а
зареждането на официалните данни се проверява за правилно четене на
десетичната запетая и за явен отказ при непълен или повреден файл.

Стартиране от корена на проекта:
    python analysis/check_monthly.py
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


def raises(func, error: type) -> bool:
    try:
        func()
    except error:
        return True
    return False


OFFICIAL_HEADER = ("month;cpi_food_mom;hicp_food_mom;cpi_food_yoy;hicp_food_yoy;"
                   "cpi_all_mom;hicp_all_mom;cpi_all_yoy;hicp_all_yoy;release;source")


def write_official(path: Path, rows: list[str], header: str = OFFICIAL_HEADER) -> Path:
    """Контролен файл във формата на reference/nsi_food_inflation.csv."""
    path.write_text("\n".join([header, *rows]) + "\n", encoding="utf-8-sig")
    return path


def main() -> int:
    # Седмици от понеделник 26.01.2026 до понеделник 04.05.2026. Всяка
    # седмица е събрана в сряда, с изключение на седмицата от 30.03,
    # събрана на 01.04, тоест вече през април.
    mondays = [date(2026, 1, 26) + timedelta(weeks=i) for i in range(15)]
    values = ([99.0]                     # януари, една седмица
              + [100.0] * 4              # февруари
              + [102.0] * 4              # март
              + [104.0] + [102.0] * 4    # април, първата е от 30.03
              + [103.0])                 # май, една седмица
    index = pd.DataFrame({"index_value": values}, index=pd.Index(mondays, name="week"))
    calendar = pd.DataFrame({"last_day": [m + timedelta(days=2) for m in mondays]},
                            index=index.index)

    print("Проверка 1: месечни средни и изменения")
    monthly = transform.monthly_index_change(index, calendar)
    check("месеците са във вида ГГГГ-ММ и в хронологичен ред",
          list(monthly.index) == ["2026-01", "2026-02", "2026-03", "2026-04", "2026-05"]
          and monthly.index.name == "month")
    check("седмицата от 30.03 със събиране на 01.04 принадлежи на април",
          int(monthly.loc["2026-03", "n_weeks"]) == 4
          and int(monthly.loc["2026-04", "n_weeks"]) == 5)
    check("месечната средна на април е 102,4",
          bool(np.isclose(monthly.loc["2026-04", "index_mean"], 102.4)))
    check("изменението през март е точно +2%",
          bool(np.isclose(monthly.loc["2026-03", "change_pct"], 2.0)))
    check("изменението през април е (102,4 / 102 − 1)·100",
          bool(np.isclose(monthly.loc["2026-04", "change_pct"], (102.4 / 102 - 1) * 100)))
    check("непълните януари и май са отбелязани като непълни",
          not monthly.loc["2026-01", "complete"] and not monthly.loc["2026-05", "complete"])
    check("месец след непълен месец не се сравнява (февруари)",
          np.isnan(monthly.loc["2026-02", "change_pct"]))
    check("непълен месец не се сравнява (май)",
          np.isnan(monthly.loc["2026-05", "change_pct"]))

    print("Проверка 2: прагове, пропуснат месец и липсващ календар")
    strict = transform.monthly_index_change(index, calendar, min_weeks=5)
    check("при праг от 5 седмици нито един месец не се сравнява",
          strict["change_pct"].isna().all())
    without_march = index[[not (date(2026, 3, 1) <= m <= date(2026, 3, 29))
                           for m in index.index]]
    gap = transform.monthly_index_change(without_march, calendar)
    check("април не се сравнява с февруари, когато март липсва",
          "2026-03" not in gap.index and np.isnan(gap.loc["2026-04", "change_pct"]))
    partial = calendar.drop(index=date(2026, 3, 30))
    fallback = transform.monthly_index_change(index, partial)
    check("без запис в календара месецът се определя от понеделника",
          int(fallback.loc["2026-03", "n_weeks"]) == 5)
    running = transform.monthly_index_change(index.loc[:date(2026, 4, 13)], calendar)
    check("неприключил последен месец не се сравнява, дори с 3 седмици",
          int(running.loc["2026-04", "n_weeks"]) == 3
          and not running.loc["2026-04", "complete"]
          and np.isnan(running.loc["2026-04", "change_pct"]))
    check("месец, след който следващото извличане е в нов месец, е приключил",
          bool(running.loc["2026-03", "complete"])
          and bool(np.isclose(running.loc["2026-03", "change_pct"], 2.0)))
    check("празен индекс връща празна таблица без грешка",
          transform.monthly_index_change(index.iloc[0:0], calendar).empty)

    print("Проверка 3: изменение, приведено към година")
    start = date(2026, 1, 5)
    half_year = pd.DataFrame(
        {"index_value": np.linspace(100.0, 101.0, 27)},
        index=pd.Index([start + timedelta(weeks=i) for i in range(27)], name="week"))
    check("+1% за 26 седмици се привежда към (1,01² − 1)·100 = 2,01%",
          bool(np.isclose(transform.annualized_change(half_year), (1.01 ** 2 - 1) * 100)))
    year = pd.DataFrame({"index_value": [100.0, 101.0]},
                        index=pd.Index([start, start + timedelta(weeks=52)], name="week"))
    check("+1% за 52 седмици остава 1%",
          bool(np.isclose(transform.annualized_change(year), 1.0)))
    holes = half_year.drop(index=half_year.index[5:20])
    check("пропуснатите седмици не скъсяват периода",
          bool(np.isclose(transform.annualized_change(holes),
                          transform.annualized_change(half_year))))
    check("при една седмица изменението не се определя",
          np.isnan(transform.annualized_change(half_year.iloc[:1])))

    print("Проверка 4: цялата верига върху контролна база")
    tmp_dir = Path(tempfile.mkdtemp(prefix="check_monthly_"))
    control_db = str(tmp_dir / "control.db")
    build_control_db(control_db)
    obs = data_access.load_price_observations(control_db, sources=["ebag"])

    def monthly_from(observations: pd.DataFrame):
        weekly = transform.weekly_regular_prices(observations)
        basket = transform.basket_index(transform.weekly_price_matrix(weekly))
        calendar_ = transform.collection_calendar(observations)
        return transform.monthly_index_change(basket, calendar_), calendar_

    # Наблюденията са всяка неделя от 01.02.2026 до 22.03.2026. Неделята
    # 01.03 е от седмицата на 23.02, но е събрана през март. Индексът е
    # геометричната средна на продукт с цена 3,20 + 0,02·k и неподвижен
    # продукт, тоест 100·√(1 + 0,00625·k).
    db_monthly, db_calendar = monthly_from(obs)
    check("февруари и март имат по 4 седмични стойности",
          list(db_monthly.index) == ["2026-02", "2026-03"]
          and list(db_monthly["n_weeks"]) == [4, 4])
    check("седмицата от 23.02 със събиране на 01.03 е отчетена в март",
          db_calendar.loc[date(2026, 2, 23), "last_day"] == date(2026, 3, 1))
    check("март още не е приключил (следващото извличане е на 29.03), затова не се сравнява",
          not db_monthly.loc["2026-03", "complete"]
          and np.isnan(db_monthly.loc["2026-03", "change_pct"]))
    weekly_db = transform.weekly_regular_prices(obs)
    closed = transform.monthly_index_change(
        transform.basket_index(transform.weekly_price_matrix(weekly_db)),
        db_calendar, ongoing=False)
    analytic = 100 * np.sqrt(1 + 0.00625 * np.arange(8))
    check("при приключило събиране (архивът на T-Market) март се сравнява с 4 седмици",
          bool(closed.loc["2026-03", "complete"])
          and bool(np.isclose(closed.loc["2026-03", "change_pct"],
                              (analytic[4:].mean() / analytic[:4].mean() - 1) * 100)))

    # Още едно извличане на 29.03 по същото правило за цената приключва
    # март, защото следващото би било през април.
    extra = obs[obs["scraped_at"] == obs["scraped_at"].max()].copy()
    extra["scraped_at"] = extra["scraped_at"] + pd.Timedelta(days=7)
    if "scraped_date" in extra.columns:
        extra["scraped_date"] = extra["scraped_at"].dt.date
    extra.loc[extra["product_id"] == 3, "price_regular"] = 3.20 + 0.02 * 8
    db_monthly, _ = monthly_from(pd.concat([obs, extra], ignore_index=True))
    analytic = 100 * np.sqrt(1 + 0.00625 * np.arange(9))
    expected = (analytic[4:].mean() / analytic[:4].mean() - 1) * 100
    check("след извличането на 29.03 март има 5 седмични стойности",
          list(db_monthly["n_weeks"]) == [4, 5] and bool(db_monthly.loc["2026-03", "complete"]))
    check("изменението през март съвпада с аналитичната стойност",
          bool(np.isclose(db_monthly.loc["2026-03", "change_pct"], expected)))

    print("Проверка 5: зареждане на официалните данни")
    good = write_official(tmp_dir / "official.csv", [
        "2026-09;0,7;0,6;1,6;1,6;-0,2;0,0;5,7;5,6;окончателни данни;https://www.nsi.bg/a.pdf",
        "2026-08;-0,1;0,0;0,8;0,9;0,6;0,8;5,1;5,0;окончателни данни;https://www.nsi.bg/b.pdf",
    ])
    official = data_access.load_official_inflation(good)
    check("месеците са подредени хронологично",
          list(official.index) == ["2026-08", "2026-09"])
    check("десетичната запетая и знакът минус се четат правилно",
          bool(np.isclose(official.loc["2026-08", "cpi_food_mom"], -0.1))
          and bool(np.isclose(official.loc["2026-09", "cpi_food_mom"], 0.7)))
    check("числовите колони са дробни числа",
          all(pd.api.types.is_float_dtype(official[c])
              for c in data_access.OFFICIAL_COLUMNS))
    check("източникът и видът на данните се запазват",
          official.loc["2026-09", "release"] == "окончателни данни"
          and official.loc["2026-09", "source"].startswith("https://"))
    check("липсващ файл предизвиква FileNotFoundError",
          raises(lambda: data_access.load_official_inflation(tmp_dir / "nyama.csv"),
                 FileNotFoundError))
    short_header = OFFICIAL_HEADER.replace(";hicp_all_yoy", "")
    broken = write_official(tmp_dir / "broken.csv",
                            ["2026-09;0,7;0,6;1,6;1,6;-0,2;0,0;5,7;окончателни;https://x"],
                            header=short_header)
    check("липсваща колона предизвиква ValueError",
          raises(lambda: data_access.load_official_inflation(broken), ValueError))
    for label, month in (("непълен запис на месеца", "2026-9"),
                         ("несъществуващ месец", "2026-13")):
        bad = write_official(tmp_dir / "bad_month.csv", [
            f"{month};0,7;0,6;1,6;1,6;-0,2;0,0;5,7;5,6;окончателни данни;https://x"])
        check(f"{label} предизвиква ValueError",
              raises(lambda: data_access.load_official_inflation(bad), ValueError))
    twice = write_official(tmp_dir / "twice.csv", [
        "2026-09;0,7;0,6;1,6;1,6;-0,2;0,0;5,7;5,6;окончателни данни;https://x",
        "2026-09;0,6;0,6;1,6;1,6;-0,2;0,0;5,7;5,6;експресна оценка;https://y",
    ])
    check("повторен месец предизвиква ValueError",
          raises(lambda: data_access.load_official_inflation(twice), ValueError))
    reference = data_access.load_official_inflation()
    check("файлът на проекта се зарежда и всеки ред сочи прессъобщение на НСИ",
          len(reference) > 0
          and reference["source"].str.startswith("https://www.nsi.bg/").all()
          and reference["release"].fillna("").str.len().gt(0).all())

    print("Проверка 6: фигура — групи стълбици, надписи и легенда")
    table = pd.DataFrame(
        {"change_pct": [0.10, 0.03], "cpi_food_mom": [-0.1, 0.7],
         "hicp_food_mom": [0.0, 0.6]},
        index=pd.Index(["2026-08", "2026-09"], name="month"))
    series = {
        "change_pct": ("Онлайн индекс", charts.MAIN, 2),
        "cpi_food_mom": ("ИПЦ, храни", charts.NEUTRAL, 1),
        "hicp_food_mom": ("ХИПЦ, храни", charts.BASELINE, 1),
    }
    probe = {}
    orig_save = charts._save

    def probing_save(fig, filename, output_dir=None):
        fig.canvas.draw()
        ax = fig.axes[0]
        probe["bars"] = sum(len(c) for c in ax.containers)
        probe["texts"] = [t.get_text() for t in ax.texts]
        probe["ticks"] = [t.get_text() for t in ax.get_xticklabels()]
        legend = ax.get_legend()
        probe["legend"] = [t.get_text() for t in legend.get_texts()] if legend else []
        return orig_save(fig, filename, output_dir)

    charts._save = probing_save
    try:
        out_fig = charts.plot_monthly_comparison(
            table, series, title="Контролно месечно сравнение",
            subtitle="Контролно подзаглавие.", note="Контролна бележка.",
            filename="control_monthly.png", output_dir=tmp_dir)
    finally:
        charts._save = orig_save

    with open(out_fig, "rb") as fh:
        check("файлът е валиден PNG", fh.read(8) == b"\x89PNG\r\n\x1a\n"
              and out_fig.stat().st_size > 10_000)
    check("по една стълбица за месец и показател (2 × 3)", probe.get("bars") == 6)
    check("стойностите са надписани със знак и точността на източника",
          probe.get("texts") == ["+0,10%", "+0,03%", "−0,1%", "+0,7%", "0,0%", "+0,6%"])
    check("месеците са изписани с думи",
          probe.get("ticks") == ["август 2026", "септември 2026"])
    check("легендата следва реда на показателите",
          probe.get("legend") == ["Онлайн индекс", "ИПЦ, храни", "ХИПЦ, храни"])

    print(f"\nФигура за визуален преглед: {out_fig}")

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
