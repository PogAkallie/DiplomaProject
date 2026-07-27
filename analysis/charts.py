"""
charts.py
Графичен слой на аналитичната част: единен стил и фигури за
дипломната работа.

Архитектурен контекст:
    products.db → data_access → transform → charts → фигури (PNG)

Модулът получава готовите седмични структури от transform.py и
единствено изчертава. Никакви изчисления върху данните не се правят
тук — ако една фигура изисква нова трансформация, тя принадлежи на
transform.py, така че да е тествана отделно от визуалния слой.

Проектни решения:
  1. Единен стил (apply_thesis_style): всички фигури в документа
     споделят шрифт, размери и цветова палитра, зададени на ЕДНО
     място. Серифният шрифт (Times New Roman, с резервен DejaVu
     Serif) съответства на оформлението на дипломната работа.
  2. Фигурите се записват като PNG с 300 dpi — достатъчна
     разделителна способност за печат — в директория figures/ в
     корена на проекта (пътят е производен от местоположението на
     модула, по същата логика като DB_NAME в database.py).
  3. Цветовата палитра е подбрана за различимост и при черно-бял
     печат (различна светлота на цветовете).
  4. Промоционалните седмици се отбелязват с плътни маркери върху
     линията на РЕДОВНАТА цена — промоционалната цена не участва в
     реда. Визуалното разделение повтаря методологичното: редовната
     цена носи инфлационния сигнал, промоцията е отделно явление.
  5. Легендата стои ИЗВЪН чертожното поле, закотвена вдясно от него,
     за да не застъпва линиите при никакво разположение на данните.
     Настройката savefig.bbox = "tight" разширява изображението, така
     че изнесената легенда се включва изцяло в записания файл.
"""

import logging
from datetime import date
from pathlib import Path

import matplotlib
matplotlib.use("Agg")  # без графичен интерфейс: файлове, не прозорци
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from matplotlib.ticker import FuncFormatter
import pandas as pd


log = logging.getLogger(__name__)

# figures/ в корена на проекта — производен път, както DB_NAME
FIGURES_DIR = Path(__file__).resolve().parent.parent / "figures"

# Палитра с различна светлота (различима и в сиви полутонове)
PALETTE = ["#1b4965", "#c1121f", "#2a9d34", "#e09f00",
           "#5e548e", "#7f4f24", "#0096c7", "#6c757d"]

DPI = 300


def apply_thesis_style() -> None:
    """
    Прилага единния стил на фигурите за целия процес.

    Извиква се ЕДНОКРАТНО преди изчертаване (всяка функция по-долу го
    прави сама — повторното прилагане е безвредно). Централизираният
    стил гарантира, че всички фигури в документа изглеждат
    еднакво, а промяна на оформлението става от едно място.
    """
    plt.rcParams.update({
        # Шрифт: серифен, съответстващ на документа; DejaVu Serif е
        # резервен вариант за среди без Times New Roman
        "font.family": "serif",
        "font.serif": ["Times New Roman", "DejaVu Serif"],
        "font.size": 11,
        "axes.titlesize": 12,
        "axes.labelsize": 11,
        "xtick.labelsize": 10,
        "ytick.labelsize": 10,
        "legend.fontsize": 10,
        # Ненатрапчива мрежа само по стойностната ос
        "axes.grid": True,
        "axes.grid.axis": "y",
        "grid.alpha": 0.3,
        "grid.linewidth": 0.6,
        # Чиста рамка
        "axes.spines.top": False,
        "axes.spines.right": False,
        # Запис
        "savefig.dpi": DPI,
        "savefig.bbox": "tight",
        "figure.figsize": (8.0, 4.5),
    })


def _save(fig, filename: str, output_dir: Path | None = None) -> Path:
    """Записва фигурата като PNG и връща пътя. Създава директорията."""
    out_dir = Path(output_dir) if output_dir else FIGURES_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / filename
    fig.savefig(path)
    plt.close(fig)
    log.info("Записана фигура: %s", path)
    return path


def _legend_right(ax) -> None:
    """
    Поставя легендата извън чертожното поле, подравнена горе вдясно.

    Изнасянето извън осите гарантира, че надписите никога не застъпват
    линиите, независимо къде минават те. bbox_to_anchor=(1.02, 1.0)
    закотвя легендата на 2% вдясно от рамката, на височината на
    горния ѝ ръб, а savefig.bbox = "tight" при записа разширява
    изображението, за да я побере.
    """
    ax.legend(loc="upper left", bbox_to_anchor=(1.02, 1.0),
              frameon=False, borderaxespad=0.0)


def _week_axis(ax, n_weeks: int | None = None) -> None:
    """
    Еднакво оформление на седмичната времева ос за всички фигури.

    Стъпката на надписите се съобразява с дължината на периода. До 16
    седмици всяка седмица получава собствен надпис, така че всяка
    точка или стълб да е еднозначно разчетима. При по-дълъг период
    надписите минават през една, а междинните седмици запазват
    второстепенни отметки без надпис, за да не се застъпват датите.

    Параметри:
      n_weeks  брой седмици в данните; при None се приема гъстият
               режим, тъй като всички текущи периоди са къси
    """
    step = 1 if (n_weeks is None or n_weeks <= 16) else 2
    ax.xaxis.set_major_locator(mdates.WeekdayLocator(byweekday=mdates.MO,
                                                     interval=step))
    ax.xaxis.set_minor_locator(mdates.WeekdayLocator(byweekday=mdates.MO))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%d.%m"))
    ax.set_xlabel("Седмица (понеделник на ISO седмицата)")
    # Наклон при гъсти надписи: датите остават четими, без да се
    # застъпват при тесни фигури.
    if step == 1:
        for label in ax.get_xticklabels():
            label.set_rotation(45)
            label.set_horizontalalignment("right")


def plot_price_trajectories(
    weekly: pd.DataFrame,
    product_ids: list[int],
    labels: dict[int, str] | None = None,
    promo_flags: pd.DataFrame | None = None,
    title: str = "Динамика на редовната цена по седмици",
    filename: str = "price_trajectories.png",
    output_dir: Path | None = None,
) -> Path:
    """
    Хронологични линии на РЕДОВНАТА цена за избрани продукти.

    Параметри:
      weekly       "дългата" седмична таблица от weekly_regular_prices
      product_ids  продуктите за изчертаване (ред = ред в легендата)
      labels       надписи за легендата по product_id; по подразбиране
                   се взема name от таблицата
      promo_flags  булевата матрица от weekly_promo_flags; ако е
                   подадена, седмиците с промоция се отбелязват с
                   плътен маркер върху линията на редовната цена
      filename     име на PNG файла в figures/
      output_dir   алтернативна директория (за тестове)

    Празнините в данните се виждат като прекъсване на линията —
    липсваща седмица НЕ се съединява с права (принципът "празнината е
    информация" от transform.py).
    """
    apply_thesis_style()
    # По-широко платно от стандартното: имената на продуктите са
    # дълги и изнесената легенда се нуждае от място, без чертожното
    # поле да се свива.
    fig, ax = plt.subplots(figsize=(9.0, 5.0))

    for i, pid in enumerate(product_ids):
        rows = weekly.loc[weekly["product_id"] == pid]
        if rows.empty:
            log.warning("Продукт %s няма седмични стойности — пропуснат.", pid)
            continue
        label = (labels or {}).get(
            pid, rows["name"].iloc[-1] if "name" in rows else str(pid))
        color = PALETTE[i % len(PALETTE)]

        # Пълна седмична ос за продукта: reindex вкарва NaN за
        # липсващите седмици и линията се прекъсва, вместо да ги
        # прескача с подвеждаща права.
        series = rows.set_index("week")["price_regular"]
        all_weeks = pd.date_range(min(series.index), max(series.index),
                                  freq="W-MON").date
        series = series.reindex(all_weeks)

        ax.plot(series.index, series.values, color=color, label=label,
                linewidth=1.8, marker=".", markersize=5)

        # Промоционални седмици: плътен маркер върху редовната цена
        if promo_flags is not None and pid in promo_flags.columns:
            promo_weeks = [w for w in series.dropna().index
                           if w in promo_flags.index
                           and bool(promo_flags.loc[w, pid])]
            if promo_weeks:
                ax.plot(promo_weeks, series.loc[promo_weeks].values,
                        linestyle="none", marker="o", markersize=8,
                        markerfacecolor="white", markeredgecolor=color,
                        markeredgewidth=1.6)

    _week_axis(ax, n_weeks=len(weekly["week"].unique()))
    ax.set_ylabel("Редовна цена (EUR)")
    ax.set_title(title)
    _legend_right(ax)

    # Обяснение на промоционалния маркер под фигурата, ако се ползва
    if promo_flags is not None:
        ax.annotate("○ седмица с промоционална цена (редовната е показана)",
                    xy=(0.01, -0.22), xycoords="axes fraction",
                    fontsize=9, color="#444444")

    return _save(fig, filename, output_dir)

def plot_basket_index(
    indices: dict[str, pd.DataFrame],
    title: str = "Кошничен ценови индекс по платформи",
    filename: str = "basket_index.png",
    output_dir: Path | None = None,
) -> Path:
    """
    Хронологични линии на кошничния индекс за една или няколко
    платформи върху обща времева ос.

    Параметри:
      indices     речник надпис → DataFrame от transform.basket_index;
                  надписът се показва в легендата и е мястото, където
                  извикващият описва платформата и размера на панела
      filename    име на PNG файла
      output_dir  директория за запис (например датираната директория
                  на изпълнението от make_figures.run_output_dir)

    Пунктираната отправна линия на ниво 100 отбелязва базовата
    стойност: движение над нея означава общо поскъпване на панела
    спрямо базовите цени, движение под нея — общо поевтиняване.
    Платформите се изчертават заедно съзнателно: индексът е
    безразмерна величина и сравнението между платформи е коректно,
    за разлика от сравнението на абсолютни цени.
    """
    apply_thesis_style()
    fig, ax = plt.subplots()

    for i, (label, idx) in enumerate(indices.items()):
        if idx.empty:
            log.warning("Индексът за %s е празен — пропуснат.", label)
            continue
        ax.plot(idx.index, idx["index_value"],
                color=PALETTE[i % len(PALETTE)], label=label,
                linewidth=1.8, marker=".", markersize=5)

    ax.axhline(100, color="#888888", linewidth=1.0, linestyle="--")

    _week_axis(ax, n_weeks=max((len(i) for i in indices.values()),
                              default=0))
    ax.set_ylabel("Индекс (базова седмица = 100)")
    ax.set_title(title)
    _legend_right(ax)

    return _save(fig, filename, output_dir)

def plot_diffusion(
    diffusion: pd.DataFrame,
    title: str = "Дифузия на ценовите промени по седмици",
    filename: str = "diffusion.png",
    output_dir: Path | None = None,
) -> Path:
    """
    Дивергентна стълбовидна диаграма на дифузията за ЕДНА платформа:
    делът на поскъпналите продукти е над нулевата линия, делът на
    поевтинелите е под нея, всяка стълбица е една седмица.

    Параметри:
      diffusion  резултатът от transform.price_change_diffusion
      filename   име на PNG файла
      output_dir директория за запис

    Защо не три ленти в пълна скала 0–100%: делът без промяна доминира
    (в данните на проекта той надхвърля 95%) и в пълна скала двата
    съдържателни дяла биха се свили до нечетими ивици. Затова фигурата
    показва само двата дяла с промяна, огледално около нулата, а делът
    без промяна е допълнението до 100% и се посочва в текста.

    Отрицателната посока е условност на изобразяването (посока
    "надолу" за поевтиняване), затова вертикалната ос показва
    абсолютни стойности.
    """
    apply_thesis_style()
    fig, ax = plt.subplots()

    if diffusion.empty:
        log.warning("Дифузията е празна — фигурата ще е без данни.")
    else:
        ax.bar(diffusion.index, diffusion["share_up"] * 100,
               width=4.6, color=PALETTE[1], edgecolor="none",
               label="Поскъпнали спрямо предходната седмица")
        ax.bar(diffusion.index, -diffusion["share_down"] * 100,
               width=4.6, color=PALETTE[2], edgecolor="none",
               label="Поевтинели спрямо предходната седмица")

    ax.axhline(0, color="#444444", linewidth=0.8)
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{abs(v):g}"))

    _week_axis(ax, n_weeks=len(diffusion))
    ax.set_ylabel("Дял от съпоставимите продукти (%)")
    ax.set_title(title)
    _legend_right(ax)

    return _save(fig, filename, output_dir)

def plot_promo_intensity(
    intensity: pd.DataFrame,
    label: str = "Дял продукти с промоционална цена",
    title: str = "Промоционална интензивност по седмици",
    filename: str = "promo_intensity.png",
    output_dir: Path | None = None,
) -> Path:
    """
    Стълбовидна диаграма на промоционалната интензивност за ЕДНА
    платформа: делът на наблюдаваните продукти от панела с
    промоционална цена през съответната седмица.

    Параметри:
      intensity  резултатът от transform.promo_intensity
      label      надпис за легендата; мястото, където извикващият
                 описва платформата и размера на панела
      filename   име на PNG файла
      output_dir директория за запис

    Цветът на стълбчетата съвпада с кехлибарения тон от палитрата и
    съзнателно се различава от червено-зелената двойка на дифузията:
    промоцията не е движение на редовната цена и не бива да се чете
    като такова. Вертикалната ос започва от нула, за да не се
    преувеличават визуално разликите между седмиците.
    """
    apply_thesis_style()
    fig, ax = plt.subplots()

    if intensity.empty:
        log.warning("Интензивността е празна — фигурата ще е без данни.")
    else:
        ax.bar(intensity.index, intensity["share_promo"] * 100,
               width=4.6, color=PALETTE[3], edgecolor="none", label=label)
        ax.set_ylim(0, intensity["share_promo"].max() * 100 * 1.15)

    _week_axis(ax, n_weeks=len(intensity))
    ax.set_ylabel("Дял продукти с промоционална цена (%)")
    ax.set_title(title)
    _legend_right(ax)

    return _save(fig, filename, output_dir)

def plot_weekly_assortment(
    assortment: pd.DataFrame,
    label_new: str = "Нови за периода продукти",
    label_repeated: str = "Наблюдавани и в предходни седмици",
    title: str = "Структура на наблюдавания асортимент по седмици",
    filename: str = "assortment.png",
    output_dir: Path | None = None,
) -> Path:
    """
    Насложена стълбовидна диаграма на асортимента за ЕДНА платформа:
    всяка стълбица е една седмица, долният сегмент са продуктите,
    наблюдавани и в предходни седмици, горният са новите за периода.

    Параметри:
      assortment  резултатът от transform.weekly_assortment
      filename    име на PNG файла
      output_dir  директория за запис

    Високият светъл сегмент седмица след седмица е визуалният
    подпис на ротационния асортимент: предложението се подменя,
    вместо да се допълва. Тъмният сегмент показва малкото ядро от
    задържали се продукти.
    """
    apply_thesis_style()
    fig, ax = plt.subplots()

    if assortment.empty:
        log.warning("Асортиментът е празен — фигурата ще е без данни.")
    else:
        ax.bar(assortment.index, assortment["n_repeated"],
               width=4.6, color=PALETTE[0], edgecolor="none",
               label=label_repeated)
        ax.bar(assortment.index, assortment["n_new"],
               bottom=assortment["n_repeated"],
               width=4.6, color=PALETTE[6], edgecolor="none",
               label=label_new)

    _week_axis(ax, n_weeks=len(assortment))
    ax.set_ylabel("Брой наблюдавани продукти")
    ax.set_title(title)
    _legend_right(ax)

    return _save(fig, filename, output_dir)