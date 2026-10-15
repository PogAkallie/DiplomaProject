"""
charts.py
Графичен слой на аналитичната част: единен стил и фигури за
дипломната работа.

Архитектурен контекст:
    products.db → data_access → transform → charts → фигури (PNG)
                                    ↓
                                  model (ARIMA) → charts

Модулът получава готовите седмични структури от transform.py и
прогнозите от model.py и единствено изчертава. Никакви изчисления
върху данните не се правят тук — ако една фигура изисква нова
трансформация, тя принадлежи на transform.py, а ако изисква оценка на
модел, на model.py, така че да е тествана отделно от визуалния слой.

Проектни решения:
  1. Печатен размер. Всяка фигура се създава с ширина 16 cm, колкото
     е ширината на текста на страница A4 с полета от 2,5 cm. При
     вмъкване в документа изображението не се смалява и шрифтът
     запазва реалния си размер между 7 и 10,5 пункта. Предишният
     вариант беше с ширина до 24 cm и с легенда, изнесена вдясно от
     чертожното поле, поради което след вмъкване текстът се свиваше
     до около 6 пункта, а легендата заемаше една трета от ширината.
  2. Единна композиция. Всяка фигура съдържа заглавие, което казва
     какво е изобразено, подзаглавие с едно кратко изречение с
     основния извод и числото, на което той стъпва, легенда над
     чертожното поле и бележка под него. Бележката съдържа източника,
     обяснява как е построена фигурата и върху колко наблюдения
     стъпва. Така фигурата се разбира и извън текста, например в
     презентацията за защитата. Константата SHOW_TITLES изключва
     заглавието и подзаглавието, когато документът ги задава в
     надписа под фигурата.
  3. Български числов запис. Десетичната запетая, интервалът като
     разделител на хилядите и знакът минус (−) следват правописа на
     текста на дипломната работа, например 100,26 и 8 510.
  4. Шрифт. Серифен, съответстващ на документа (Times New Roman), с
     метрично съвместими резервни шрифтове (Liberation Serif, TeX
     Gyre Termes). Затова фигурите изглеждат еднакво независимо дали
     са създадени под Windows, или в средата за проверки под Linux.
  5. Цветът носи значение. Поскъпването е червено, поевтиняването
     синьо, неизменността сива, промоцията оранжева, а основният ред
     тъмносин. Двуполюсната двойка червено и синьо е проверена за
     различимост при протанопия и деутеранопия и остава различима при
     черно-бял печат, тъй като посоката се предава и от положението
     спрямо нулевата линия.
  6. Числови надписи. Стойностите са изписани директно върху
     стълбиците и точките, защото печатната фигура няма подсказки при
     посочване с мишката, а движенията на редовните цени са в рамките
     на десети от процента и не се разчитат точно по скалата. Всеки
     надпис има тънък бял ореол, за да остава четим, когато минава
     над линия, мрежа или доверителна ивица.
  7. Легендата стои над чертожното поле, а не вдясно от него, така
     че цялата ширина остава за данните. Фигура с един ред данни също
     има легенда, защото тя обяснява и помощните елементи, като
     доверителната ивица или средната стойност.
"""

import logging
import math
from datetime import date, timedelta
from pathlib import Path

import matplotlib
matplotlib.use("Agg")  # без графичен интерфейс: файлове, не прозорци
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
import matplotlib.patheffects as path_effects
from matplotlib.legend_handler import HandlerTuple
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
from matplotlib.ticker import FixedLocator, FuncFormatter, MaxNLocator
import numpy as np
import pandas as pd


log = logging.getLogger(__name__)

# figures/ в корена на проекта - производен път, както DB_NAME
FIGURES_DIR = Path(__file__).resolve().parent.parent / "figures"

DPI = 300
FIG_WIDTH = 6.3          # инча = 16 cm, ширината на текста на страницата
SHOW_TITLES = True       # False: без заглавие и подзаглавие в изображението

# ---------------------------------------------------------------------------
# Цветове и размери
# ---------------------------------------------------------------------------
# Текстът използва само неутрални тонове, а цветът е запазен за
# данните. Цветна е единствено маркировката (линия, стълбица, точка),
# докато числата и надписите остават в тъмно сиво, за да са четими и
# при светлите тонове на палитрата.

INK = "#1a1a1a"          # основен текст и числови надписи
INK_2 = "#4d4c48"        # подзаглавие, надписи на осите
MUTED = "#77766f"        # бележки, второстепенни надписи
GRID = "#e6e5df"         # мрежа
AXIS = "#9a998f"         # оси и деления
BASELINE = "#55544f"     # нулева линия и база 100
MISSING = "#f1f0ec"      # фон на седмица без данни

MAIN = "#1c5cab"         # основен ред: индекс, редовна цена
MAIN_LIGHT = "#86b6ef"   # светъл тон на основния: нови оферти, брой връзки
UP = "#cc3b3b"           # поскъпване
DOWN = "#2a78d6"         # поевтиняване
NEUTRAL = "#9a998f"      # без промяна, сравнителен ред
PROMO = "#eb6834"        # промоционална цена и интензивност
BAND = "#2a78d6"         # доверителна ивица (с прозрачност)
UP_FADED = "#ebb1b1"     # поскъпване, ненадеждно отличимо от нулата
DOWN_FADED = "#aac9ef"   # поевтиняване, ненадеждно отличимо от нулата

# Категорийна палитра в постоянен ред (проверена за различимост на
# съседните двойки). Цвят се присвоява по поредност на реда и никога
# не се генерира нов.
PALETTE = [MAIN, PROMO, "#1baf7a", "#6250d6", "#e87ba4", "#eda100",
           "#008300", UP]

# Подредени скали за разпределението на размера на промените, от
# светло към тъмно, тоест от малки към големи промени.
DOWN_RAMP = ["#86b6ef", "#5598e7", "#2a78d6", "#1c5cab", "#0d366b"]
UP_RAMP = ["#f0948a", "#e4655c", "#cc3b3b", "#a52a2a", "#6e1818"]

TITLE_SIZE = 10.5
SUBTITLE_SIZE = 8.5
LEGEND_SIZE = 8
NOTE_SIZE = 7
LABEL_SIZE = 7.5
LABEL_COLOR = INK

# Разстояния на композицията в инчове
_TEXT_X = 0.04           # ляво поле на заглавието, легендата и бележката
_TOP_PAD = 0.05
_LEGEND_ROW = 0.21

_NBSP = "\u00a0"   # непрекъсваем интервал между хилядите
_MINUS = "\u2212"  # типографски знак минус
_MONTHS = ["януари", "февруари", "март", "април", "май", "юни", "юли",
           "август", "септември", "октомври", "ноември", "декември"]


def apply_thesis_style() -> None:
    """
    Прилага единния стил на фигурите за целия процес.

    Извиква се преди всяко изчертаване (всяка функция по-долу го прави
    сама, повторното прилагане е безвредно). Централизираният стил
    гарантира, че всички фигури в документа изглеждат еднакво, а
    промяна на оформлението става от едно място.
    """
    plt.rcParams.update({
        # Шрифт: серифен, съответстващ на документа, с метрично
        # съвместими резервни шрифтове за среди без Times New Roman
        "font.family": "serif",
        "font.serif": ["Times New Roman", "Liberation Serif",
                       "TeX Gyre Termes", "Nimbus Roman", "DejaVu Serif"],
        "font.size": 8.5,
        "axes.titlesize": 8.5,
        "axes.labelsize": 8.5,
        "axes.labelcolor": INK_2,
        "xtick.labelsize": 7.5,
        "ytick.labelsize": 7.5,
        "xtick.color": AXIS,
        "ytick.color": AXIS,
        "xtick.labelcolor": INK_2,
        "ytick.labelcolor": INK_2,
        "xtick.major.size": 3.0,
        "xtick.minor.size": 1.8,
        "ytick.major.size": 0.0,
        "xtick.major.width": 0.6,
        "xtick.minor.width": 0.5,
        "legend.fontsize": LEGEND_SIZE,
        "legend.frameon": False,
        "axes.unicode_minus": True,
        # Ненатрапчива плътна мрежа само по стойностната ос
        "axes.grid": True,
        "axes.grid.axis": "y",
        "axes.axisbelow": True,
        "grid.color": GRID,
        "grid.linewidth": 0.6,
        "grid.linestyle": "-",
        # Чиста рамка: само лявата и долната ос, в тънка сива линия
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.edgecolor": AXIS,
        "axes.linewidth": 0.6,
        "lines.solid_capstyle": "round",
        "lines.solid_joinstyle": "round",
        "hatch.linewidth": 0.8,
        # Запис
        "figure.facecolor": "white",
        "savefig.facecolor": "white",
        "savefig.dpi": DPI,
        "savefig.bbox": "tight",
        "savefig.pad_inches": 0.05,
        "figure.figsize": (FIG_WIDTH, 3.4),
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


# ---------------------------------------------------------------------------
# Числов и календарен запис
# ---------------------------------------------------------------------------

def fmt_number(value, decimals: int = 0, sign: bool = False,
               percent: bool = False) -> str:
    """
    Записва число по българския правопис: десетична запетая, интервал
    между хилядите и истински знак минус.

    Параметри:
      decimals  брой знаци след десетичната запетая
      sign      при True положителните стойности получават знак +,
                което е нужно при изменения
      percent   при True към числото се добавя знакът %

    Стойност, която след закръгляване е нула, се записва без знак,
    така че не се появява „−0,00“.
    """
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return ""
    rounded = round(float(value), decimals)
    text = f"{abs(rounded):_.{decimals}f}".replace(".", ",").replace("_", _NBSP)
    if rounded < 0:
        text = _MINUS + text
    elif sign and rounded > 0:
        text = "+" + text
    return text + ("%" if percent else "")


def fmt_date(day: date, with_year: bool = True) -> str:
    """Дата с наименование на месеца, например „5 октомври 2026 г.“."""
    text = f"{day.day} {_MONTHS[day.month - 1]}"
    return f"{text} {day.year} г." if with_year else text


def fmt_period(first: date, last: date) -> str:
    """Период „от … до …“ с година само в края, ако тя е обща."""
    if first.year == last.year:
        return f"от {fmt_date(first, with_year=False)} до {fmt_date(last)}"
    return f"от {fmt_date(first)} до {fmt_date(last)}"


def _locator(nbins: int = 5, integer: bool = False) -> MaxNLocator:
    """
    Деления на кръгли стойности: 1, 2 или 5, умножени по степен на 10.
    Така надписът на всяко деление е точен при най-малкия нужен брой
    знаци след запетаята и не се получава закръгляне като 0,725 → 0,73.
    """
    return MaxNLocator(nbins=nbins, steps=[1, 2, 5, 10], integer=integer)


def _auto_formatter(axis, percent: bool = False, absolute: bool = False,
                    min_decimals: int = 0) -> FuncFormatter:
    """
    Форматиращ обект, който избира броя знаци след запетаята според
    стъпката между деленията на оста, а не предварително.

    Предишният вариант задаваше броя знаци твърдо и при деления през
    0,025 или 1,2 надписите се закръгляха до стойности, различни от
    действителните, например делението 4,8% беше надписано 5%.
    Стъпката се взема от действително поставените деления в момента на
    изчертаване, поради което резултатът е верен при всякакъв мащаб.
    """
    def formatter(value, _position):
        locations = np.sort(np.asarray(axis.get_majorticklocs(), dtype=float))
        steps = np.diff(locations)
        step = float(steps[steps > 0].min()) if (steps > 0).any() else 1.0
        decimals = 0
        while decimals < 4 and abs(round(step, decimals) - step) > step * 1e-6:
            decimals += 1
        shown = abs(value) if absolute else value
        return fmt_number(shown, max(decimals, min_decimals), percent=percent)
    return FuncFormatter(formatter)


# ---------------------------------------------------------------------------
# Композиция: заглавие, подзаглавие, легенда, чертожно поле, бележка
# ---------------------------------------------------------------------------
# Разположението се изчислява в инчове, а не с автоматичното подреждане
# на matplotlib. Причината е, че заглавието, подзаглавието и бележката
# имат различна дължина при различните фигури и се пренасят на нови
# редове. Затова височината им се измерва след изписването и
# чертожното поле заема точно оставащото място, без застъпване и без
# празни ивици.


def _height(artist, renderer, fig) -> float:
    """Височина на изписан текст в инчове."""
    return artist.get_window_extent(renderer).height / fig.dpi


def _wrap(fig, renderer, text: str, width: float, **kwargs) -> str:
    """
    Пренася текста на редове, така че всеки ред да е по-тесен от width
    инча. Ширината се измерва с действителния шрифт, а не по брой
    знаци, тъй като българските думи са с различна дължина.
    """
    probe = fig.text(0, 0, "", **kwargs)
    lines: list[str] = []
    for paragraph in text.split("\n"):
        current = ""
        for word in paragraph.split(" "):
            candidate = word if not current else f"{current} {word}"
            probe.set_text(candidate)
            too_wide = probe.get_window_extent(renderer).width / fig.dpi > width
            if too_wide and current:
                lines.append(current)
                current = word
            else:
                current = candidate
        lines.append(current)
    probe.remove()
    return "\n".join(lines)


def _figure(height: float, title: str | None = None,
            subtitle: str | None = None, note: str | None = None, *,
            nrows: int = 1, ncols: int = 1,
            height_ratios=None, width_ratios=None,
            left: float = 0.62, right: float = 0.12, bottom: float = 0.42,
            legend_rows: int = 1, hspace: float = 0.3, wspace: float = 0.3,
            sharex: bool = False, top_gap: float = 0.04,
            row_gap: float | None = None):
    """
    Създава фигура с единната композиция и връща (fig, axes).

    Параметри:
      height       височина на фигурата в инчове (ширината е FIG_WIDTH)
      title        заглавие с получер шрифт
      subtitle     обяснение на изобразеното, пренася се автоматично
      note         бележка с източника и методологичните уточнения
      left, right  полета на чертожното поле в инчове
      bottom       място под чертожното поле за деленията и надписа на
                   хоризонталната ос, в инчове
      legend_rows  брой редове, запазени за легендата над полето
      top_gap      разстояние между легендата и горния ръб на полето в
                   инчове. При малките графики по продукт то включва и
                   наименованието над всяка графика.
      row_gap      разстояние между редовете графики в инчове. Ако е
                   подадено, замества относителния параметър hspace, за
                   да остава мястото за надписите постоянно независимо
                   от височината на фигурата.

    Мястото за легендата се запомня във fig, за да може _legend_above
    да я постави точно под подзаглавието.
    """
    fig = plt.figure(figsize=(FIG_WIDTH, height))
    renderer = fig.canvas.get_renderer()
    width = FIG_WIDTH - 2 * _TEXT_X
    x0 = _TEXT_X / FIG_WIDTH

    y = height - _TOP_PAD
    if SHOW_TITLES and title:
        wrapped = _wrap(fig, renderer, title, width, fontsize=TITLE_SIZE,
                        fontweight="bold")
        artist = fig.text(x0, y / height, wrapped, fontsize=TITLE_SIZE,
                          fontweight="bold", color=INK, ha="left", va="top")
        y -= _height(artist, renderer, fig) + 0.05
    if SHOW_TITLES and subtitle:
        wrapped = _wrap(fig, renderer, subtitle, width, fontsize=SUBTITLE_SIZE)
        artist = fig.text(x0, y / height, wrapped, fontsize=SUBTITLE_SIZE,
                          color=INK_2, ha="left", va="top", linespacing=1.25)
        y -= _height(artist, renderer, fig) + 0.07
    fig._legend_top = y / height
    y -= legend_rows * _LEGEND_ROW
    body_top = y - top_gap

    y_bottom = 0.03
    if note:
        wrapped = _wrap(fig, renderer, note, width, fontsize=NOTE_SIZE)
        artist = fig.text(x0, y_bottom / height, wrapped, fontsize=NOTE_SIZE,
                          color=MUTED, ha="left", va="bottom", linespacing=1.25)
        y_bottom += _height(artist, renderer, fig) + 0.08
    body_bottom = y_bottom + bottom

    if row_gap is not None and nrows > 1:
        axes_height = (body_top - body_bottom - row_gap * (nrows - 1)) / nrows
        hspace = row_gap / max(axes_height, 0.1)

    grid = fig.add_gridspec(
        nrows, ncols,
        left=left / FIG_WIDTH, right=1 - right / FIG_WIDTH,
        top=body_top / height, bottom=body_bottom / height,
        height_ratios=height_ratios, width_ratios=width_ratios,
        hspace=hspace, wspace=wspace,
    )
    axes = []
    for r in range(nrows):
        for c in range(ncols):
            shared = axes[0] if (sharex and axes) else None
            axes.append(fig.add_subplot(grid[r, c], sharex=shared))
    return fig, axes


def _legend_above(fig, ax, handles=None, labels=None, ncol: int | None = None,
                  **kwargs):
    """
    Поставя легендата над чертожното поле, подравнена с левия край на
    заглавието. Легендата принадлежи на ax (ax.get_legend() я връща),
    но е закотвена в координатите на фигурата, поради което никога не
    застъпва данните.
    """
    if handles is None:
        handles, labels = ax.get_legend_handles_labels()
    if not handles:
        return None
    return ax.legend(
        handles, labels,
        loc="upper left",
        bbox_to_anchor=(_TEXT_X / FIG_WIDTH, getattr(fig, "_legend_top", 0.95)),
        bbox_transform=fig.transFigure,
        ncol=ncol or len(handles),
        frameon=False, borderaxespad=0.0, borderpad=0.0,
        handlelength=1.5, handleheight=0.75, handletextpad=0.5,
        columnspacing=1.5, fontsize=LEGEND_SIZE, labelcolor=INK,
        **kwargs,
    )


# ---------------------------------------------------------------------------
# Седмична времева ос
# ---------------------------------------------------------------------------

def _all_weeks(weeks) -> list[date]:
    """
    Пълната седмична решетка от първата до последната седмица, без
    пропуски. Липсващите в данните седмици остават на мястото си по
    оста и се виждат като празнина, вместо съседните седмици да се
    слепят.
    """
    present = sorted({pd.Timestamp(w).date() for w in weeks})
    if not present:
        return []
    out, current = [], present[0]
    while current <= present[-1]:
        out.append(current)
        current += timedelta(days=7)
    return out


def _x(weeks) -> np.ndarray:
    """Седмиците като числа по оста на датите (за стълбици с ширина в дни)."""
    return mdates.date2num(pd.to_datetime(list(weeks)))


def _week_axis(ax, weeks, label: bool = True) -> None:
    """
    Еднакво оформление на седмичната ос за всички фигури.

    До 15 седмици всяка седмица получава надпис, а при по-дълъг период
    надписът е през една седмица. Броенето започва от последната
    седмица, така че най-новите данни винаги са надписани, а
    междинните седмици запазват кратко деление без надпис.
    """
    if not weeks:
        return
    positions = _x(weeks)
    step = 1 if len(weeks) <= 15 else 2 if len(weeks) <= 30 else 4
    start = (len(weeks) - 1) % step
    ax.set_xlim(positions[0] - 4.2, positions[-1] + 4.2)
    ax.xaxis.set_major_locator(FixedLocator(positions[start::step]))
    ax.xaxis.set_minor_locator(FixedLocator(positions))
    ax.xaxis.set_major_formatter(
        FuncFormatter(lambda v, _: mdates.num2date(v).strftime("%d.%m")))
    ax.tick_params(axis="x", which="minor", color=AXIS)
    if label:
        ax.set_xlabel("Седмица (дата на понеделника)", labelpad=4)


def _mark_missing(ax, weeks_full, weeks_present, text: bool = True) -> list[date]:
    """
    Отбелязва седмиците без данни със светла вертикална ивица и, ако
    е поискано, с надпис „няма данни“. Връща списъка с тези седмици.
    """
    present = {pd.Timestamp(w).date() for w in weeks_present}
    missing = [w for w in weeks_full if w not in present]
    for week in missing:
        x = _x([week])[0]
        ax.axvspan(x - 3.5, x + 3.5, color=MISSING, zorder=0, linewidth=0)
        if text:
            ax.text(x, 0.03, "няма\nданни", transform=ax.get_xaxis_transform(),
                    ha="center", va="bottom", fontsize=NOTE_SIZE, color=MUTED,
                    linespacing=1.1)
    return missing


# ---------------------------------------------------------------------------
# Числови надписи
# ---------------------------------------------------------------------------

_HALO = [path_effects.withStroke(linewidth=2.2, foreground="white")]


def _annotate(ax, text: str, xy, offset=(0, 4), ha="center", va="bottom",
              color=LABEL_COLOR, size=LABEL_SIZE, halo=True, **kwargs):
    """Единственото място, където се определя видът на числовия надпис."""
    kwargs.setdefault("zorder", 6)
    artist = ax.annotate(text, xy=xy, xytext=offset, textcoords="offset points",
                         ha=ha, va=va, fontsize=size, color=color, **kwargs)
    if halo:
        artist.set_path_effects(_HALO)
    return artist


def _label_line(ax, xs, ys, decimals: int = 2) -> None:
    """
    Надписва всяка точка на линия, като избира страната според формата
    на линията около точката.

    Връх се надписва отгоре, дъно отдолу. При възходящ участък
    надписът застава горе вляво от точката, а при низходящ горе вдясно,
    тоест в ъгъла, през който линията не минава. Така надписите не се
    застъпват с отсечките, без да се разчита на ръчно подреждане.
    """
    points = [(x, float(y)) for x, y in zip(xs, ys)
              if y is not None and np.isfinite(y)]
    for i, (x, y) in enumerate(points):
        prev_y = points[i - 1][1] if i > 0 else None
        next_y = points[i + 1][1] if i + 1 < len(points) else None
        neighbours = [v for v in (prev_y, next_y) if v is not None]
        if not neighbours or y >= max(neighbours):
            place = (0, 5, "center", "bottom")
        elif y <= min(neighbours):
            place = (0, -6, "center", "top")
        elif prev_y is not None and next_y is not None and prev_y < y < next_y:
            place = (-3, 4, "right", "bottom")
        else:
            place = (3, 4, "left", "bottom")
        dx, dy, ha, va = place
        _annotate(ax, fmt_number(y, decimals), (x, y), (dx, dy), ha, va)


def _percent_decimals(values) -> int:
    """
    Брой знаци след запетаята според големината на дяловете. Под пет
    процента разликите между седмиците се виждат едва във втория знак,
    поради което закръгляването до цяло число би ги заличило.
    """
    finite = [abs(v) for v in values if v is not None and np.isfinite(v)]
    largest = max(finite, default=0)
    if largest < 5:
        return 2
    if largest < 20:
        return 1
    return 0


# ---------------------------------------------------------------------------
# Хронологични фигури
# ---------------------------------------------------------------------------

def plot_basket_index(
    indices: dict[str, pd.DataFrame],
    title: str = "Кошничен ценови индекс",
    filename: str = "basket_index.png",
    output_dir: Path | None = None,
    subtitle: str | None = None,
    note: str | None = None,
    reference: tuple[str, pd.DataFrame] | None = None,
    label_values: bool = True,
) -> Path:
    """
    Хронологична линия на кошничния индекс с доверителна ивица.

    Параметри:
      indices       речник надпис → DataFrame от transform.basket_index;
                    ако първият ред има колони ci_low и ci_high (от
                    transform.basket_index_ci), около линията се изчертава
                    доверителната ивица
      subtitle      обяснение под заглавието (метод, панел, извод)
      note          бележка с източника под фигурата
      reference     незадължителен сравнителен ред (надпис, DataFrame),
                    изчертан с тънка сива прекъсната линия. Използва се за
                    индекса преди изключването на продуктите със сменена
                    търговска единица, така че ефектът от изключването е
                    видим, а не само описан.
      label_values  дали точките на първия ред да носят стойностите си

    Хоризонталната линия на ниво 100 отбелязва базата. Движение над нея
    означава общо поскъпване на панела спрямо първата седмица, движение
    под нея общо поевтиняване. Стойностите се изписват с два знака след
    запетаята, защото наблюдаваните движения са в рамките на десети от
    процента и закръгляване до цяло число би показало 100 навсякъде.
    """
    apply_thesis_style()
    with_reference = reference is not None and not reference[1].empty
    fig, (ax,) = _figure(3.5 + (0.2 if with_reference else 0), title, subtitle,
                         note, legend_rows=2 if with_reference else 1)

    handles: list = []
    values: list[float] = []
    weeks: set = set()
    band_handle = None
    first_line = None

    for i, (label, idx) in enumerate(indices.items()):
        if idx.empty:
            log.warning("Индексът за %s е празен — пропуснат.", label)
            continue
        color = PALETTE[i % len(PALETTE)]
        x = _x(idx.index)
        y = idx["index_value"].to_numpy(dtype=float)
        weeks |= set(idx.index)
        values += list(y)
        if i == 0 and {"ci_low", "ci_high"} <= set(idx.columns):
            ax.fill_between(x, idx["ci_low"].to_numpy(dtype=float),
                            idx["ci_high"].to_numpy(dtype=float),
                            color=BAND, alpha=0.15, linewidth=0, zorder=1)
            band_handle = Patch(facecolor=BAND, alpha=0.15, edgecolor="none",
                                label="95% доверителен интервал")
            values += list(idx["ci_low"]) + list(idx["ci_high"])
        line, = ax.plot(x, y, color=color, linewidth=1.8, marker="o",
                        markersize=3.6, markerfacecolor=color,
                        markeredgecolor="white", markeredgewidth=0.7,
                        zorder=4, label=label)
        handles.append(line)
        if first_line is None:
            first_line = (x, y)

    if reference is not None and not reference[1].empty:
        ref_label, ref = reference
        ref_line, = ax.plot(_x(ref.index), ref["index_value"].to_numpy(dtype=float),
                            color=NEUTRAL, linewidth=1.0, linestyle=(0, (3, 2)),
                            zorder=3, label=ref_label)
        values += list(ref["index_value"])
        weeks |= set(ref.index)
        reference_handle = ref_line
    else:
        reference_handle = None

    if band_handle is not None:
        handles.append(band_handle)
    if reference_handle is not None:
        handles.append(reference_handle)

    ax.axhline(100, color=BASELINE, linewidth=0.8, zorder=2)

    finite = [v for v in values if np.isfinite(v)]
    if finite:
        low, high = min(finite + [100.0]), max(finite + [100.0])
        span = max(high - low, 0.1)
        ax.set_ylim(low - 0.2 * span, high + 0.24 * span)
    ax.yaxis.set_major_locator(_locator(6))
    ax.yaxis.set_major_formatter(_auto_formatter(ax.yaxis, min_decimals=2))
    ax.set_ylabel("Индекс (първа седмица = 100)")
    _week_axis(ax, _all_weeks(weeks))

    if label_values and first_line is not None:
        _label_line(ax, *first_line, decimals=2)

    _legend_above(fig, ax, handles, [h.get_label() for h in handles],
                  ncol=2 if with_reference else None)
    return _save(fig, filename, output_dir)


def plot_chained_basket_index(
    chained: pd.DataFrame,
    label: str = "Индекс в рамките на отрязъка",
    title: str = "Верижен кошничен ценови индекс",
    filename: str = "chained_basket_index.png",
    output_dir: Path | None = None,
    subtitle: str | None = None,
    note: str | None = None,
    continuity: pd.DataFrame | None = None,
    min_overlap: int | None = None,
) -> Path:
    """
    Верижен кошничен индекс за платформа с ротационен асортимент.

    Параметри:
      chained      резултатът от transform.chained_basket_index
      label        надпис на линията на индекса в легендата
      continuity   резултатът от transform.assortment_continuity за
                   ВСИЧКИ седмици. Ако е подаден, долното поле показва
                   броя съпоставени оферти и за седмиците, в които
                   веригата е прекъсната, а не само за отрязъците.
      min_overlap  прагът на transform.chained_basket_index, изчертан
                   като хоризонтална линия в долното поле, за да е
                   видимо защо при по-малко общи оферти връзка няма

    Фигурата има две полета с обща времева ос. Горното показва
    стойността на индекса в рамките на всеки непрекъснат отрязък, като
    всеки отрязък започва от 100. Долното показва върху колко
    съпоставени оферти стъпва всяка връзка. Двете заедно предпазват от
    погрешен прочит. Неизменният индекс не означава неподвижни цени
    на целия асортимент, а само на тясната и прекъсната обща част
    между съседните седмици, която долното поле прави видима.
    """
    apply_thesis_style()
    fig, (ax_top, ax_bottom) = _figure(
        4.1, title, subtitle, note, nrows=2, height_ratios=[1.0, 1.2],
        sharex=True, hspace=0.16, legend_rows=2 if min_overlap else 1)

    weeks_present = set(chained.index)
    if continuity is not None and not continuity.empty:
        weeks_present |= set(continuity.index)
    weeks_full = _all_weeks(weeks_present)

    line_handle = None
    if chained.empty:
        log.warning("Верижният индекс е празен — фигурата ще е без данни.")
    else:
        for _, part in chained.groupby("segment", sort=True):
            line, = ax_top.plot(_x(part.index),
                                part["index_value"].to_numpy(dtype=float),
                                color=MAIN, linewidth=1.8, marker="o",
                                markersize=3.6, markeredgecolor="white",
                                markeredgewidth=0.7, zorder=4)
            line_handle = line_handle or line
        deviation = float((chained["index_value"] - 100).abs().max())
        half = max(deviation * 1.8, 0.25)
        ax_top.set_ylim(100 - half, 100 + half)
        # Надпис само там, където индексът се отклонява от базата,
        # тъй като повторението на 100,00 във всяка точка не носи
        # информация.
        for x, value in zip(_x(chained.index), chained["index_value"]):
            if abs(value - 100) >= 0.005:
                _annotate(ax_top, fmt_number(value, 2), (x, value), (0, -6),
                          va="top")
    ax_top.axhline(100, color=BASELINE, linewidth=0.8, zorder=2)
    ax_top.yaxis.set_major_locator(_locator(4))
    ax_top.yaxis.set_major_formatter(_auto_formatter(ax_top.yaxis, min_decimals=2))
    ax_top.set_ylabel("Индекс")
    ax_top.tick_params(axis="x", which="both", labelbottom=False)

    if continuity is not None and not continuity.empty:
        counts = continuity["n_matched"]
    else:
        counts = chained["matched"] if not chained.empty else pd.Series(dtype=float)
    positions = _x(counts.index)
    bars = ax_bottom.bar(positions, counts.to_numpy(dtype=float), width=4.4,
                         color=MAIN_LIGHT, zorder=2,
                         label="Оферти, наблюдавани и в предходната седмица")
    for x, n in zip(positions, counts.to_numpy()):
        _annotate(ax_bottom, fmt_number(n), (x, n), (0, 2),
                  color=INK if n else MUTED, size=LABEL_SIZE - 0.5)
    top = max(float(counts.max()) if len(counts) else 0, min_overlap or 0, 1)
    ax_bottom.set_ylim(0, top * 1.22)
    threshold_handle = None
    if min_overlap:
        threshold_handle = ax_bottom.axhline(
            min_overlap, color=BASELINE, linewidth=0.8, linestyle=(0, (3, 2)),
            zorder=3, label=f"Минимум за връзка ({min_overlap} оферти)")
    ax_bottom.yaxis.set_major_locator(_locator(4, integer=True))
    ax_bottom.yaxis.set_major_formatter(_auto_formatter(ax_bottom.yaxis))
    ax_bottom.set_ylabel("Съпоставени оферти")

    for axis, with_text in ((ax_top, False), (ax_bottom, True)):
        _mark_missing(axis, weeks_full, weeks_present, text=with_text)
    _week_axis(ax_bottom, weeks_full)
    fig.align_ylabels([ax_top, ax_bottom])

    pairs = [(line_handle, label),
             (bars, "Оферти, наблюдавани и в предходната седмица"),
             (threshold_handle,
              threshold_handle.get_label() if threshold_handle is not None else "")]
    pairs = [(h, text) for h, text in pairs if h is not None]
    _legend_above(fig, ax_top, [h for h, _ in pairs], [t for _, t in pairs],
                  ncol=min(len(pairs), 2))
    return _save(fig, filename, output_dir)


def plot_price_trajectories(
    weekly: pd.DataFrame,
    product_ids: list[int],
    labels: dict[int, str] | None = None,
    promo_flags: pd.DataFrame | None = None,
    title: str = "Динамика на редовната цена по седмици",
    filename: str = "price_trajectories.png",
    output_dir: Path | None = None,
    promo_prices: pd.DataFrame | None = None,
    subtitle: str | None = None,
    note: str | None = None,
    panel_notes: dict[int, str] | None = None,
    ncols: int = 3,
) -> Path:
    """
    Редовната цена на избрани продукти като отделни малки графики, по
    една за продукт.

    Параметри:
      weekly        "дългата" седмична таблица от weekly_regular_prices
      product_ids   продуктите за изчертаване, в реда на графиките
      labels        наименования над графиките по product_id; по
                    подразбиране се взема name от таблицата
      promo_flags   булевата матрица от weekly_promo_flags. Използва се,
                    когато не са подадени промоционални цени, и тогава
                    промоционалните седмици се отбелязват с празен кръг
                    върху линията на редовната цена.
      promo_prices  матрицата от weekly_promo_prices. Ако е подадена,
                    промоционалната цена се изчертава като самостоятелна
                    оранжева точка, свързана с редовната цена от същата
                    седмица с тънка вертикална отсечка, чиято дължина
                    показва дълбочината на отстъпката.
      panel_notes   кратки бележки под наименованието на всяка графика,
                    например брой промоционални седмици и отстъпка

    Защо отделни графики вместо обща. При обща скала продуктите с
    близки цени се застъпват (в T-Market оризът и олиото са на точно
    2,04 евро и линията на единия изчезва под другата), а продуктите
    с ниска цена се свиват до плоска черта в дъното. Отделните графики
    имат собствена скала, поради което всяка промяна е видима, а
    числовите надписи показват точния размер.

    Промоционалната цена не участва в никакво изчисление. Тя е
    показана, за да се види, че ценовата активност тече през
    промоциите, докато редовната цена остава неподвижна. Празнините в
    данните прекъсват линията, вместо да се съединяват с права.
    """
    apply_thesis_style()
    present = []
    for pid in product_ids:
        if (weekly["product_id"] == pid).any():
            present.append(pid)
        else:
            log.warning("Продукт %s няма седмични стойности — пропуснат.", pid)
    n = max(len(present), 1)
    ncols = max(1, min(ncols, n))
    nrows = math.ceil(n / ncols)
    header = 0.40 if panel_notes else 0.24   # наименование и бележка над графиката
    axes_height, tick_band = 1.12, 0.24
    height = (1.95 + header + nrows * axes_height
              + (nrows - 1) * (tick_band + header))
    fig, axes = _figure(height, title, subtitle, note,
                        nrows=nrows, ncols=ncols, left=0.42, right=0.08,
                        bottom=tick_band, top_gap=header,
                        row_gap=tick_band + header, wspace=0.32)

    weeks_full = _all_weeks(weekly["week"].unique()) if len(weekly) else []
    positions = _x(weeks_full)
    by_week = dict(zip(weeks_full, positions))
    use_prices = promo_prices is not None and not promo_prices.empty

    def _by_date(frame):
        """Копие с индекс от обекти date, за подравняване с weeks_full."""
        out = frame.copy()
        out.index = [pd.Timestamp(w).date() for w in out.index]
        return out

    prices = _by_date(promo_prices) if use_prices else None
    flags = _by_date(promo_flags) if promo_flags is not None else None
    regular_handle = promo_handle = None

    for ax, pid in zip(axes, present):
        rows = weekly.loc[weekly["product_id"] == pid]
        name = (labels or {}).get(pid, rows["name"].iloc[-1] if "name" in rows else str(pid))
        series = _by_date(rows.set_index("week")["price_regular"]).reindex(weeks_full)

        # Стъпаловидна линия: редовната цена остава постоянна до
        # промяната си, а промяната е настъпила някъде между двете
        # седмични наблюдения, затова стъпалото стои по средата.
        line, = ax.plot(positions, series.to_numpy(dtype=float), color=MAIN,
                        linewidth=1.6, drawstyle="steps-mid", zorder=3,
                        label="Редовна цена")
        ax.plot(positions, series.to_numpy(dtype=float), linestyle="none",
                marker="o", markersize=2.6, color=MAIN, markeredgewidth=0,
                zorder=3)
        regular_handle = regular_handle or line
        values = list(series.dropna())

        if prices is not None and pid in prices.columns:
            shown = prices[pid].reindex(weeks_full).dropna()
            if len(shown):
                xs = [by_week[w] for w in shown.index]
                ax.vlines(xs, shown.to_numpy(dtype=float),
                          series.reindex(shown.index).to_numpy(dtype=float),
                          color=PROMO, linewidth=0.8, alpha=0.7, zorder=2)
                dots, = ax.plot(xs, shown.to_numpy(dtype=float),
                                linestyle="none", marker="o", markersize=4.2,
                                markerfacecolor=PROMO, markeredgecolor="white",
                                markeredgewidth=0.6, zorder=4,
                                label="Промоционална цена")
                promo_handle = promo_handle or dots
                values += list(shown)
        elif flags is not None and pid in flags.columns:
            flagged = [w for w in series.dropna().index
                       if w in flags.index and bool(flags.loc[w, pid])]
            if flagged:
                dots, = ax.plot([by_week[w] for w in flagged],
                                series.loc[flagged].to_numpy(dtype=float),
                                linestyle="none", marker="o", markersize=5.5,
                                markerfacecolor="white", markeredgecolor=PROMO,
                                markeredgewidth=1.2, zorder=4,
                                label="Седмица с промоционална цена")
                promo_handle = promo_handle or dots

        # Надписи: първата стойност и всяка действителна промяна на
        # редовната цена, тоест точно моментите, които фигурата показва.
        # При повече от три промени, каквито имат пресните продукти,
        # надписите в малкото поле биха се застъпили, затова тогава се
        # надписват само първата, най-ниската, най-високата и последната
        # стойност.
        observed = series.dropna()
        changes = int((observed.diff().iloc[1:] != 0).sum())
        if changes > 3:
            keep = {observed.index[0], observed.idxmin(), observed.idxmax(),
                    observed.index[-1]}
        else:
            keep = None
        previous = None
        for week, value in observed.items():
            first = previous is None
            if (first or value != previous) and (keep is None or week in keep):
                # Вдясно от точката, защото стъпалото е вляво от нея.
                _annotate(ax, fmt_number(value, 2), (by_week[week], value),
                          (-2, 4) if first else (-1, 4), ha="left")
            previous = value

        low, high = min(values), max(values)
        span = max(high - low, high * 0.08)
        ax.set_ylim(low - 0.22 * span, high + 0.32 * span)
        ax.yaxis.set_major_locator(_locator(4))
        ax.yaxis.set_major_formatter(_auto_formatter(ax.yaxis, min_decimals=2))
        ax.tick_params(axis="y", labelsize=7)
        ax.tick_params(axis="x", labelsize=7)
        _week_axis(ax, weeks_full, label=False)
        # Не повече от пет надписа на оста, за да не се слепват датите в
        # тясното поле при по-дълъг период.
        step = max(1, math.ceil(len(weeks_full) / 5))
        ax.xaxis.set_major_locator(FixedLocator(positions[(len(positions) - 1) % step::step]))
        ax.set_title(name, loc="left", fontsize=8, fontweight="bold",
                     color=INK, pad=13 if panel_notes else 4)
        if panel_notes and pid in panel_notes:
            ax.text(0, 1.035, panel_notes[pid], transform=ax.transAxes,
                    fontsize=NOTE_SIZE, color=MUTED, ha="left", va="bottom")

    for ax in axes[len(present):]:
        ax.set_visible(False)
    if present:
        axes[0].set_ylabel("EUR")
        for row_start in range(ncols, len(present), ncols):
            axes[row_start].set_ylabel("EUR")

    handles = [h for h in (regular_handle, promo_handle) if h is not None]
    _legend_above(fig, axes[0], handles, [h.get_label() for h in handles])
    return _save(fig, filename, output_dir)


# ---------------------------------------------------------------------------
# Стълбовидни фигури върху седмичната ос
# ---------------------------------------------------------------------------

def _diverging_weeks(ax, weeks, up, down, decimals: int, percent: bool) -> None:
    """
    Обща основа на двете фигури за посоката на промените: стълбиците на
    поскъпналите са над нулевата линия, а на поевтинелите под нея, с
    числов надпис в края на всяка стълбица. Нулевите стойности също
    получават надпис в по-светъл тон, за да е ясно, че седмицата е без
    промени, а не без данни.
    """
    positions = _x(weeks)
    ax.bar(positions, up, width=4.3, color=UP, zorder=2, label="Поскъпнали")
    ax.bar(positions, -down, width=4.3, color=DOWN, zorder=2, label="Поевтинели")
    def text(value):
        return fmt_number(value, decimals, percent=percent) if value else "0"

    for x, value in zip(positions, up):
        _annotate(ax, text(value), (x, value), (0, 2),
                  color=INK if value else MUTED)
    for x, value in zip(positions, down):
        _annotate(ax, text(value), (x, -value), (0, -2.5), va="top",
                  color=INK if value else MUTED)
    ax.axhline(0, color=BASELINE, linewidth=0.8, zorder=3)
    high = max(float(np.nanmax(up)) if len(up) else 0, 1e-9)
    low = max(float(np.nanmax(down)) if len(down) else 0, 1e-9)
    reach = max(high, low)
    ax.set_ylim(-max(low, reach * 0.25) * 1.25, max(high, reach * 0.25) * 1.2)
    ax.yaxis.set_major_locator(_locator(6, integer=not percent))
    ax.yaxis.set_major_formatter(
        _auto_formatter(ax.yaxis, percent=percent, absolute=True))


def plot_change_direction(
    diffusion: pd.DataFrame,
    label_platform: str = "",
    title: str = "Брой продукти по посока на седмичната промяна",
    filename: str = "change_direction.png",
    output_dir: Path | None = None,
    subtitle: str | None = None,
    note: str | None = None,
) -> Path:
    """
    Брой продукти с повишена и с понижена редовна цена спрямо
    предходната седмица, изобразен огледално около нулевата линия.

    Параметри:
      diffusion       резултатът от transform.price_change_diffusion
      label_platform  кратко описание на платформата и панела. Използва
                      се като подзаглавие, ако subtitle не е подаден.

    Фигурата замества варианта с прекъсната вертикална ос, при който
    сивите стълбици на неподвижните продукти заемаха и двете полета и
    затрудняваха сравнението. Неизменните продукти са огромното
    мнозинство (над 96% от сравнимите във всяка седмица) и техният дял
    се посочва в подзаглавието, а фигурата разгръща само
    съдържателната част, тоест броя и посоката на действителните
    промени. Огледалното разположение позволява посоката да се чете и
    при черно-бял печат.
    """
    apply_thesis_style()
    fig, (ax,) = _figure(3.45, title, subtitle or label_platform or None, note)
    if diffusion.empty:
        log.warning("Дифузията е празна — фигурата ще е без данни.")
        return _save(fig, filename, output_dir)

    _diverging_weeks(ax, diffusion.index, diffusion["n_up"].to_numpy(dtype=float),
                     diffusion["n_down"].to_numpy(dtype=float), 0, False)
    ax.set_ylabel("Брой продукти")
    _week_axis(ax, _all_weeks(diffusion.index))
    _legend_above(fig, ax)
    return _save(fig, filename, output_dir)


def plot_diffusion(
    diffusion: pd.DataFrame,
    title: str = "Дифузия на ценовите промени по седмици",
    filename: str = "diffusion.png",
    output_dir: Path | None = None,
    subtitle: str | None = None,
    note: str | None = None,
) -> Path:
    """
    Дифузия на промените за ЕДНА платформа: делът на поскъпналите
    продукти е над нулевата линия, делът на поевтинелите под нея.

    Параметри:
      diffusion  резултатът от transform.price_change_diffusion

    Фигурата е двойникът в дялове на plot_change_direction. Делът без
    промяна не се изчертава, защото е допълнението до 100% и в пълна
    скала би свил двата съдържателни дяла до невидими ивици. Той се
    посочва в подзаглавието.
    """
    apply_thesis_style()
    fig, (ax,) = _figure(3.45, title, subtitle, note)
    if diffusion.empty:
        log.warning("Дифузията е празна — фигурата ще е без данни.")
        return _save(fig, filename, output_dir)

    up = diffusion["share_up"].to_numpy(dtype=float) * 100
    down = diffusion["share_down"].to_numpy(dtype=float) * 100
    _diverging_weeks(ax, diffusion.index, up, down,
                     _percent_decimals(list(up) + list(down)), True)
    ax.set_ylabel("Дял от сравнимите продукти")
    _week_axis(ax, _all_weeks(diffusion.index))
    _legend_above(fig, ax)
    return _save(fig, filename, output_dir)


def plot_promo_intensity(
    intensity: pd.DataFrame,
    label: str = "Дял на продуктите с промоционална цена",
    title: str = "Промоционална интензивност по седмици",
    filename: str = "promo_intensity.png",
    output_dir: Path | None = None,
    subtitle: str | None = None,
    note: str | None = None,
    flagged_weeks=None,
    flagged_label: str = "Седмица със специфично извличане (вж. бележката)",
) -> Path:
    """
    Стълбовидна диаграма на промоционалната интензивност за ЕДНА
    платформа: делът на наблюдаваните продукти с промоционална цена
    през съответната седмица.

    Параметри:
      intensity      резултатът от transform.promo_intensity
      label          надпис на стълбиците в легендата
      flagged_weeks  седмици, които се отбелязват с щриховка и звездичка
                     до стойността, например седмиците на Lidl с
                     извличане в петък или събота
      flagged_label  обяснението на щриховката в легендата

    Хоризонталната линия е средната стойност за периода. Тя позволява
    отделната седмица да се прецени спрямо обичайното равнище, без
    читателят да пресмята. Вертикалната ос започва от нула, за да не
    се преувеличават визуално разликите между седмиците. Седмиците без
    данни остават на мястото си по оста като светла ивица.
    """
    apply_thesis_style()
    fig, (ax,) = _figure(3.4, title, subtitle, note)
    if intensity.empty:
        log.warning("Интензивността е празна — фигурата ще е без данни.")
        return _save(fig, filename, output_dir)

    weeks_full = _all_weeks(intensity.index)
    flagged = {pd.Timestamp(w).date() for w in (flagged_weeks or [])}
    share = intensity["share_promo"].to_numpy(dtype=float) * 100
    weeks = [pd.Timestamp(w).date() for w in intensity.index]
    positions = _x(weeks)
    width = 4.6 if len(weeks_full) <= 16 else 4.9

    bars = ax.bar(positions, share, width=width, color=PROMO, zorder=2, label=label)
    handles = [bars]
    is_flagged = [w in flagged for w in weeks]
    if any(is_flagged):
        ax.bar(positions[is_flagged], share[is_flagged], width=width,
               facecolor="none", edgecolor="white", hatch="////", linewidth=0,
               zorder=3)
        handles.append(Patch(facecolor=PROMO, edgecolor="white", hatch="////",
                             linewidth=0, label=flagged_label))

    mean = float(np.nanmean(share))
    decimals = 1 if np.nanmax(share) < 20 else 0
    mean_line = ax.axhline(mean, color=INK_2, linewidth=0.9,
                           linestyle=(0, (4, 2)), zorder=2.5,
                           label=f"Средно за периода ({fmt_number(mean, 1, percent=True)})")
    handles.insert(1, mean_line)

    size = LABEL_SIZE if len(weeks_full) <= 16 else LABEL_SIZE - 1
    for x, value, flag in zip(positions, share, is_flagged):
        text = fmt_number(value, decimals) + ("*" if flag else "")
        _annotate(ax, text, (x, value), (0, 2), size=size)

    _mark_missing(ax, weeks_full, weeks)
    ax.set_ylim(0, np.nanmax(share) * 1.2)
    ax.yaxis.set_major_locator(_locator(5))
    ax.yaxis.set_major_formatter(_auto_formatter(ax.yaxis, percent=True))
    ax.set_ylabel("Дял с промоционална цена")
    _week_axis(ax, weeks_full)
    _legend_above(fig, ax, handles, [h.get_label() for h in handles])
    return _save(fig, filename, output_dir)


def plot_weekly_assortment(
    assortment: pd.DataFrame,
    label_new: str = "Нови за периода оферти",
    label_repeated: str = "Наблюдавани и в предходна седмица",
    title: str = "Структура на наблюдавания асортимент по седмици",
    filename: str = "assortment.png",
    output_dir: Path | None = None,
    subtitle: str | None = None,
    note: str | None = None,
    flagged_weeks=None,
) -> Path:
    """
    Наслоена стълбовидна диаграма на асортимента за ЕДНА платформа.
    Общата височина на стълбицата е броят наблюдавани продукти през
    седмицата, тъмната ѝ основа са продуктите, наблюдавани и в
    предходни седмици, а светлата горна част са новите за периода.

    Параметри:
      assortment     резултатът от transform.weekly_assortment
      flagged_weeks  седмици, чийто общ брой получава звездичка,
                     например седмиците с извличане в петък или събота

    Наслояването е избрано, защото двете части са съставки на едно цяло
    и общата височина сама по себе си е показател. Тъмната основа
    започва от нулата, поради което броят на повторените продукти се
    сравнява пряко между седмиците. Над всяка стълбица стои общият
    брой, а броят на повторените е изписан в основата, когато има
    такива. Седмица само със светла част означава, че предложението е
    сменено изцяло спрямо всичко наблюдавано дотогава.
    """
    apply_thesis_style()
    fig, (ax,) = _figure(3.5, title, subtitle, note)
    if assortment.empty:
        log.warning("Асортиментът е празен — фигурата ще е без данни.")
        return _save(fig, filename, output_dir)

    weeks_full = _all_weeks(assortment.index)
    weeks = [pd.Timestamp(w).date() for w in assortment.index]
    flagged = {pd.Timestamp(w).date() for w in (flagged_weeks or [])}
    positions = _x(weeks)
    repeated = assortment["n_repeated"].to_numpy(dtype=float)
    new = assortment["n_new"].to_numpy(dtype=float)
    total = assortment["n_observed"].to_numpy(dtype=float)
    width = 4.6 if len(weeks_full) <= 16 else 4.9

    ax.bar(positions, repeated, width=width, color=MAIN, edgecolor="white",
           linewidth=0.5, zorder=2, label=label_repeated)
    ax.bar(positions, new, bottom=repeated, width=width, color=MAIN_LIGHT,
           edgecolor="white", linewidth=0.5, zorder=2, label=label_new)

    top = float(np.nanmax(total)) if len(total) else 1.0
    ax.set_ylim(0, top * 1.16)
    # Височина на една бройка в пунктове, за да се реши дали броят на
    # повторените се побира вътре в тъмната основа на стълбицата.
    axes_points = ax.get_position().height * fig.get_figheight() * 72
    points_per_unit = axes_points / (top * 1.16)
    size = LABEL_SIZE if len(weeks_full) <= 16 else LABEL_SIZE - 1

    for x, week, rep, tot in zip(positions, weeks, repeated, total):
        text = fmt_number(tot) + ("*" if week in flagged else "")
        _annotate(ax, text, (x, tot), (0, 2), size=size)
        if rep > 0:
            if rep * points_per_unit >= size + 4:
                _annotate(ax, fmt_number(rep), (x, rep / 2), (0, 0), va="center",
                          color="white", size=size - 0.5, halo=False)
            else:
                _annotate(ax, fmt_number(rep), (x, rep), (0, 1.5),
                          color=INK_2, size=size - 0.5, halo=False)

    _mark_missing(ax, weeks_full, weeks)
    ax.yaxis.set_major_locator(_locator(5, integer=True))
    ax.yaxis.set_major_formatter(_auto_formatter(ax.yaxis))
    ax.set_ylabel("Брой наблюдавани оферти")
    _week_axis(ax, weeks_full)
    _legend_above(fig, ax)
    return _save(fig, filename, output_dir)


# ---------------------------------------------------------------------------
# Фигури без времева ос
# ---------------------------------------------------------------------------

def plot_category_change(
    changes: pd.DataFrame,
    title: str = "Изменение на ценовия индекс по категории",
    filename: str = "category_change.png",
    output_dir: Path | None = None,
    subtitle: str | None = None,
    note: str | None = None,
    total_change: float | None = None,
) -> Path:
    """
    Хоризонтална стълбовидна диаграма на изменението на категорийния
    индекс за целия наблюдаван период.

    Параметри:
      changes       резултатът от transform.category_change; ако има
                    колони ci_low и ci_high, около всяка стойност се
                    изчертава доверителният ѝ интервал
      total_change  изменението на общия индекс в проценти, изчертано
                    като вертикална отправна линия

    Категориите са подредени по размера на изменението, поради което
    крайните случаи стоят в двата края на фигурата. В скобите след
    името е броят продукти от панела, защото категория с хиляди
    продукти и категория с няколкостотин не носят еднаква тежест.

    Категориите, чийто доверителен интервал включва нулата, са в
    по-светъл тон. Изменението им не се отличава надеждно от липса на
    изменение и не бива да се тълкува като поскъпване или
    поевтиняване. Пример за това в данните на eBag са „Плодове и
    зеленчуци", чието изменение от +0,73% стъпва на широк интервал,
    защото свежите продукти имат големи единични промени.
    """
    apply_thesis_style()
    height = 1.55 + 0.29 * max(len(changes), 1)
    fig, (ax,) = _figure(height, title, subtitle, note, left=1.85, right=0.2,
                         bottom=0.36)
    if changes.empty:
        log.warning("Категорийната разбивка е празна — фигурата ще е без данни.")
        return _save(fig, filename, output_dir)

    ordered = changes.sort_values("change_pct")
    positions = np.arange(len(ordered))
    values = ordered["change_pct"].to_numpy(dtype=float)
    has_ci = {"ci_low", "ci_high"} <= set(ordered.columns)
    if has_ci:
        lows = ordered["ci_low"].to_numpy(dtype=float)
        highs = ordered["ci_high"].to_numpy(dtype=float)
        reliable = ~((lows <= 0) & (highs >= 0))
    else:
        lows = highs = values
        reliable = np.ones(len(values), dtype=bool)

    faded = ~reliable
    colors = [
        (UP_FADED if v > 0 else DOWN_FADED if v < 0 else NEUTRAL) if fade
        else (UP if v > 0 else DOWN if v < 0 else NEUTRAL)
        for v, fade in zip(values, faded)
    ]
    ax.barh(positions, values, height=0.58, color=colors, zorder=2)
    if has_ci:
        ax.errorbar(values, positions, xerr=[values - lows, highs - values],
                    fmt="none", ecolor=INK_2, elinewidth=0.8, capsize=2.2,
                    capthick=0.8, zorder=4)

    for position, value, low, high in zip(positions, values, lows, highs):
        end = max(high, value, 0) if value >= 0 else min(low, value, 0)
        _annotate(ax, fmt_number(value, 2, sign=True, percent=True),
                  (end, position), (5 if value >= 0 else -5, 0),
                  ha="left" if value >= 0 else "right", va="center")

    ax.set_yticks(positions)
    ax.set_yticklabels([f"{name} ({fmt_number(n)})"
                        for name, n in zip(ordered.index, ordered["n_products"])],
                       fontsize=8)
    ax.tick_params(axis="y", length=0, labelcolor=INK)
    ax.axvline(0, color=BASELINE, linewidth=0.8, zorder=3)

    # Посоката се чете от положението спрямо нулата и от знака на
    # надписа, затова легендата обяснява само помощните елементи.
    handles: list = []
    labels: list[str] = []
    if has_ci:
        handles.append(Line2D([], [], color=INK_2, linewidth=0.8, marker="|",
                              markersize=6))
        labels.append("95% доверителен интервал")
    if faded.any():
        handles.append((Patch(facecolor=UP_FADED), Patch(facecolor=DOWN_FADED)))
        labels.append("Интервалът включва нулата")
    if total_change is not None:
        total_line = ax.axvline(total_change, color=INK_2, linewidth=0.9,
                                linestyle=(0, (4, 2)), zorder=1)
        handles.append(total_line)
        labels.append(
            f"Общ индекс ({fmt_number(total_change, 2, sign=True, percent=True)})")

    extent_low = min(float(np.nanmin(lows)), 0.0)
    extent_high = max(float(np.nanmax(highs)), 0.0)
    span = max(extent_high - extent_low, 0.2)
    ax.set_xlim(extent_low - 0.16 * span, extent_high + 0.2 * span)
    ax.set_ylim(-0.6, len(ordered) - 0.4)
    ax.xaxis.set_major_locator(_locator(7))
    ax.xaxis.set_major_formatter(_auto_formatter(ax.xaxis, percent=True))
    ax.set_xlabel("Изменение спрямо първата седмица")
    ax.grid(axis="x", visible=True)
    ax.grid(axis="y", visible=False)
    _legend_above(fig, ax, handles, labels,
                  handler_map={tuple: HandlerTuple(ndivide=None, pad=0.0)})
    return _save(fig, filename, output_dir)


def _interval_label(lower: float, upper: float) -> str:
    """Надпис на интервал от разпределението: (−5; −2], ≤ −20 или > 20."""
    if not np.isfinite(lower):
        return f"≤ {fmt_number(upper)}"
    if not np.isfinite(upper):
        return f"> {fmt_number(lower)}"
    right = ")" if upper == 0 else "]"
    return f"({fmt_number(lower)}; {fmt_number(upper)}{right}"


def plot_change_distribution(
    distribution: pd.DataFrame,
    title: str = "Разпределение на размера на ценовите промени",
    filename: str = "change_distribution.png",
    output_dir: Path | None = None,
    subtitle: str | None = None,
    note: str | None = None,
) -> Path:
    """
    Стълбовидна диаграма на разпределението на размера на
    регистрираните промени в редовната цена.

    Параметри:
      distribution  резултатът от transform.change_distribution

    Интервалите на поевтиняването са в сини тонове, а на поскъпването в
    червени, като тонът е по-тъмен при по-големите промени. Надписите на
    оста са в математически запис на интервал, (−5; −2] означава
    промени над −5% до −2% включително, защото интервалите включват
    горната си граница. Над всяка стълбица стои броят промени, а под
    него делът им от всички регистрирани промени.

    Неподвижните продукти съзнателно не участват. Те са мнозинството и
    биха струпали цялото разпределение в нулевия интервал. Броят им се
    посочва във фигурата за посоката на промяната.
    """
    apply_thesis_style()
    fig, (ax,) = _figure(3.45, title, subtitle, note, bottom=0.46)
    if distribution.empty:
        log.warning("Разпределението е празно — фигурата ще е без данни.")
        return _save(fig, filename, output_dir)

    positions = np.arange(len(distribution))
    directions = list(distribution["direction"])
    down_count = directions.count("надолу")
    colors = []
    for i, direction in enumerate(directions):
        if direction == "надолу":
            rank = down_count - 1 - i
            colors.append(DOWN_RAMP[min(rank, len(DOWN_RAMP) - 1)])
        else:
            rank = i - down_count
            colors.append(UP_RAMP[min(rank, len(UP_RAMP) - 1)])

    counts = distribution["n"].to_numpy(dtype=float)
    ax.bar(positions, counts, color=colors, width=0.72, zorder=2)
    total = counts.sum()
    shares = (distribution["share"].to_numpy(dtype=float)
              if "share" in distribution.columns
              else counts / total if total else np.zeros_like(counts))
    for x, n, share in zip(positions, counts, shares):
        _annotate(ax, f"{fmt_number(n)}\n{fmt_number(share * 100, 1, percent=True)}",
                  (x, n), (0, 2), linespacing=1.0)

    if {"lower", "upper"} <= set(distribution.columns):
        tick_labels = [_interval_label(lo, up) for lo, up in
                       zip(distribution["lower"], distribution["upper"])]
    else:
        tick_labels = list(distribution["label"])
    ax.set_xticks(positions)
    ax.set_xticklabels(tick_labels, fontsize=7.5)
    ax.tick_params(axis="x", length=0)
    if 0 < down_count < len(distribution):
        ax.axvline(down_count - 0.5, color=BASELINE, linewidth=0.8, zorder=1)
    ax.set_ylim(0, counts.max() * 1.25 if counts.max() > 0 else 1)
    ax.yaxis.set_major_locator(_locator(5, integer=True))
    ax.yaxis.set_major_formatter(_auto_formatter(ax.yaxis))
    ax.set_ylabel("Брой промени")
    ax.set_xlabel("Изменение на редовната цена спрямо предходната седмица (%)",
                  labelpad=5)

    handles = [Patch(facecolor=DOWN_RAMP[2], label="Поевтиняване"),
               Patch(facecolor=UP_RAMP[2], label="Поскъпване")]
    _legend_above(fig, ax, handles, [h.get_label() for h in handles])
    return _save(fig, filename, output_dir)


# ---------------------------------------------------------------------------
# Описателна статистика
# ---------------------------------------------------------------------------

def _price_tick(value, _position=None) -> str:
    """Надпис на логаритмичната ценова ос: 0,1; 0,5; 1; 2; 50."""
    if value <= 0:
        return ""
    return fmt_number(value, 1 if value < 1 else 0)


def plot_price_distribution(
    stats: pd.DataFrame,
    title: str = "Разпределение на редовните цени по категории",
    filename: str = "price_distribution.png",
    output_dir: Path | None = None,
    subtitle: str | None = None,
    note: str | None = None,
    total_label: str = "Общо",
) -> Path:
    """
    Хоризонтални кутии с разпределението на редовните цени по категории.

    Параметри:
      stats        резултатът от transform.price_level_statistics. Всички
                   стойности, включително процентилите, са изчислени
                   там, а тук само се изчертават.
      total_label  наименованието на обобщаващия ред. Той се изчертава
                   най-долу и е отделен от категориите с тънка линия.

    Кутията обхваща средната половина от цените, тоест от първия до
    третия квартил. Чертата в нея е медианата, ромбът е средната цена,
    а мустаците стигат от 5-ия до 95-ия процентил. Крайните стойности
    не се изчертават, защото единични продукти със стотици евро цена
    биха свили останалите кутии до черти. Те са в таблицата до
    фигурата. Скалата е логаритмична, защото цените варират от няколко
    стотинки до десетки евро и при равномерна скала евтините категории
    биха се слели в лявия край. Числото вдясно от всяка кутия е
    медианната цена.
    """
    apply_thesis_style()
    categories = [name for name in stats.index if name != total_label]
    rows = categories[::-1]                  # най-високата медиана горе
    has_total = total_label in stats.index
    if has_total:
        rows = [total_label] + rows          # обобщаващият ред най-долу
    height = 1.65 + 0.30 * max(len(rows), 1)
    fig, (ax,) = _figure(height, title, subtitle, note, left=2.05, right=0.25,
                         bottom=0.40)
    if stats.empty:
        log.warning("Статистиката е празна — фигурата ще е без данни.")
        return _save(fig, filename, output_dir)

    box_height = 0.56
    for position, name in enumerate(rows):
        row = stats.loc[name]
        is_total = name == total_label
        face = MAIN if is_total else MAIN_LIGHT
        ax.hlines(position, row["p05"], row["q1"], color=INK_2, linewidth=0.8, zorder=2)
        ax.hlines(position, row["q3"], row["p95"], color=INK_2, linewidth=0.8, zorder=2)
        ax.vlines([row["p05"], row["p95"]], position - box_height * 0.28,
                  position + box_height * 0.28, color=INK_2, linewidth=0.8, zorder=2)
        ax.barh(position, row["q3"] - row["q1"], left=row["q1"], height=box_height,
                color=face, edgecolor=MAIN, linewidth=0.7, zorder=3)
        ax.vlines(row["median"], position - box_height / 2, position + box_height / 2,
                  color="white" if is_total else MAIN, linewidth=1.8, zorder=4)
        ax.plot(row["mean"], position, marker="D", markersize=3.6,
                markerfacecolor="white", markeredgecolor=INK, markeredgewidth=0.8,
                linestyle="none", zorder=5)
        _annotate(ax, fmt_number(row["median"], 2), (row["p95"], position), (5, 0),
                  ha="left", va="center")

    if has_total and categories:
        ax.axhline(0.5, color=AXIS, linewidth=0.6, zorder=1)

    ax.set_yticks(range(len(rows)))
    ax.set_yticklabels([f"{name} ({fmt_number(stats.loc[name, 'n_products'])})"
                        for name in rows], fontsize=8)
    for label, name in zip(ax.get_yticklabels(), rows):
        if name == total_label:
            label.set_fontweight("bold")
    ax.tick_params(axis="y", length=0, labelcolor=INK)
    ax.set_ylim(-0.6, len(rows) - 0.4)

    ax.set_xscale("log")
    low = float(stats["p05"].min())
    high = float(stats["p95"].max())
    ax.set_xlim(low / 1.5, high * 2.4)
    ticks = [t for t in (0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 50, 100, 200, 500)
             if low / 1.5 <= t <= high * 2.4]
    ax.xaxis.set_major_locator(FixedLocator(ticks))
    ax.xaxis.set_minor_locator(FixedLocator([]))
    ax.xaxis.set_major_formatter(FuncFormatter(_price_tick))
    ax.set_xlabel("Редовна цена в евро (логаритмична скала)")
    ax.grid(axis="x", visible=True)
    ax.grid(axis="y", visible=False)

    handles = [
        Patch(facecolor=MAIN_LIGHT, edgecolor=MAIN, linewidth=0.7),
        Line2D([], [], color=MAIN, linewidth=1.8),
        Line2D([], [], color="none", marker="D", markersize=3.6,
               markerfacecolor="white", markeredgecolor=INK),
        Line2D([], [], color=INK_2, linewidth=0.8, marker="|", markersize=6),
    ]
    labels = ["Средни 50% от цените", "Медиана", "Средна цена",
              "От 5-ия до 95-ия процентил"]
    _legend_above(fig, ax, handles, labels)
    return _save(fig, filename, output_dir)


# ---------------------------------------------------------------------------
# Категориите във времето
# ---------------------------------------------------------------------------

def plot_category_trends(
    trends: pd.DataFrame,
    overall: pd.DataFrame | None = None,
    order: list[str] | None = None,
    panel_notes: dict[str, str] | None = None,
    title: str = "Динамика на цените по категории",
    filename: str = "category_trends.png",
    output_dir: Path | None = None,
    subtitle: str | None = None,
    note: str | None = None,
    ncols: int = 3,
) -> Path:
    """
    Отделна малка графика за всяка категория с хронологичния ред на
    категорийния индекс.

    Параметри:
      trends       резултатът от transform.category_trends. Ако има
                   колони ci_low и ci_high, около линията се изчертава
                   доверителната ивица.
      overall      резултатът от transform.basket_index. Изчертава се
                   във всяка графика като тънка сива прекъсната линия,
                   така че отклонението на категорията от общото
                   движение се вижда веднага.
      order        редът на графиките. По подразбиране категориите са
                   подредени по крайната си стойност, от най-голямото
                   поскъпване към най-голямото поевтиняване.
      panel_notes  кратка бележка под наименованието на всяка графика,
                   например изменението и броят продукти. Тя замества
                   числовия надпис на последната точка.

    Всички графики имат обща вертикална скала. Така размерът на
    движенията се сравнява пряко между категориите, а категория с
    плоска линия наистина е неподвижна, вместо да изглежда раздвижена
    от собствения си мащаб.
    """
    apply_thesis_style()
    if order is None:
        last = trends.sort_values("week").groupby("category")["index_value"].last()
        order = list(last.sort_values(ascending=False).index)
    n = max(len(order), 1)
    ncols = max(1, min(ncols, n))
    nrows = math.ceil(n / ncols)
    header = 0.40 if panel_notes else 0.24
    axes_height, tick_band = 1.0, 0.24
    height = 1.95 + header + nrows * axes_height + (nrows - 1) * (tick_band + header)
    fig, axes = _figure(height, title, subtitle, note, nrows=nrows, ncols=ncols,
                        left=0.55, right=0.1, bottom=tick_band, top_gap=header,
                        row_gap=tick_band + header, wspace=0.18)
    if trends.empty:
        log.warning("Хронологичният ред по категории е празен.")
        return _save(fig, filename, output_dir)

    weeks_full = _all_weeks(trends["week"].unique())
    positions = _x(weeks_full)
    by_week = dict(zip(weeks_full, positions))
    has_ci = {"ci_low", "ci_high"} <= set(trends.columns)

    # Общата скала се определя от самите индекси, а не от ивиците.
    # Ивицата на малка категория с резки промени, каквато са пресните
    # плодове и зеленчуци, е няколко пъти по-широка от движението на
    # останалите категории и би ги свела до плоски линии. Затова тя
    # може да излезе извън полето, което само по себе си показва, че
    # неопределеността ѝ е голяма.
    values = list(trends["index_value"]) + [100.0]
    if overall is not None and not overall.empty:
        values += list(overall["index_value"])
    finite = [v for v in values if np.isfinite(v)]
    low, high = min(finite), max(finite)
    span = max(high - low, 0.2)
    limits = (low - 0.22 * span, high + 0.25 * span)

    line_handle = band_handle = overall_handle = None
    for ax, category in zip(axes, order):
        part = trends[trends["category"] == category].sort_values("week")
        xs = [by_week[pd.Timestamp(w).date()] for w in part["week"]]
        if has_ci:
            ax.fill_between(xs, part["ci_low"].to_numpy(dtype=float),
                            part["ci_high"].to_numpy(dtype=float),
                            color=BAND, alpha=0.15, linewidth=0, zorder=1)
            band_handle = band_handle or Patch(facecolor=BAND, alpha=0.15,
                                               edgecolor="none")
        if overall is not None and not overall.empty:
            ref, = ax.plot(_x(overall.index), overall["index_value"].to_numpy(dtype=float),
                           color=NEUTRAL, linewidth=0.9, linestyle=(0, (3, 2)), zorder=2)
            overall_handle = overall_handle or ref
        ax.axhline(100, color=BASELINE, linewidth=0.6, zorder=1.5)
        line, = ax.plot(xs, part["index_value"].to_numpy(dtype=float), color=MAIN,
                        linewidth=1.5, marker="o", markersize=2.4,
                        markeredgewidth=0, zorder=4)
        line_handle = line_handle or line
        # Крайната стойност не се надписва върху линията, защото е
        # посочена в бележката над графиката, а надпис в малкото поле би
        # се застъпил с общия индекс или с ивицата.

        ax.set_ylim(*limits)
        ax.yaxis.set_major_locator(_locator(4))
        ax.yaxis.set_major_formatter(_auto_formatter(ax.yaxis, min_decimals=1))
        ax.tick_params(axis="y", labelsize=7)
        ax.tick_params(axis="x", labelsize=7)
        _week_axis(ax, weeks_full, label=False)
        step = max(1, math.ceil(len(weeks_full) / 4))
        ax.xaxis.set_major_locator(
            FixedLocator(positions[(len(positions) - 1) % step::step]))
        ax.set_title(category, loc="left", fontsize=8, fontweight="bold",
                     color=INK, pad=13 if panel_notes else 4)
        if panel_notes and category in panel_notes:
            ax.text(0, 1.035, panel_notes[category], transform=ax.transAxes,
                    fontsize=NOTE_SIZE, color=MUTED, ha="left", va="bottom")

    for index, ax in enumerate(axes):
        if index >= len(order):
            ax.set_visible(False)
        elif index % ncols:
            ax.tick_params(axis="y", labelleft=False)
    for row_start in range(0, len(order), ncols):
        axes[row_start].set_ylabel("Индекс")

    pairs = [(line_handle, "Индекс на категорията"),
             (band_handle, "95% доверителен интервал"),
             (overall_handle, "Общ индекс")]
    pairs = [(h, label) for h, label in pairs if h is not None]
    _legend_above(fig, axes[0], [h for h, _ in pairs], [label for _, label in pairs])
    return _save(fig, filename, output_dir)


# ---------------------------------------------------------------------------
# Модел ARIMA
# ---------------------------------------------------------------------------

def plot_arima_forecast(
    history: pd.DataFrame,
    forecast: pd.DataFrame,
    model_label: str = "Прогноза",
    reference: pd.DataFrame | None = None,
    reference_label: str | None = None,
    title: str = "Модел ARIMA и прогноза на индекса",
    filename: str = "arima_forecast.png",
    output_dir: Path | None = None,
    subtitle: str | None = None,
    note: str | None = None,
) -> Path:
    """
    Хронологичният ред на индекса и прогнозата на модела ARIMA с
    интервалите ѝ.

    Параметри:
      history          наблюдаваният индекс, седмица → index_value
      forecast         прогнозата от model.IndexModel.forecast с колони
                       mean, lo80, hi80, lo95, hi95 в скалата на индекса
      model_label      надписът на прогнозата в легендата, например
                       наименованието на избрания модел
      reference        незадължителна сравнителна прогноза със същите
                       колони, изчертана с тънка сива прекъсната линия.
                       Използва се за модела с дрейф, когато изборът е
                       паднал върху модел без дрейф, така че читателят
                       вижда и двата възможни прочита на тенденцията.
      reference_label  надписът на сравнителната прогноза

    Прогнозата започва от последната наблюдавана стойност. Двете
    ивици показват интервалите от 80% и 95%, в които се очаква да
    попадне бъдещата стойност. Те се разширяват с всяка следваща
    седмица, защото неопределеността се натрупва. Вертикалната линия
    отделя наблюдаваната част от прогнозата.
    """
    apply_thesis_style()
    with_reference = reference is not None and not reference.empty
    fig, (ax,) = _figure(3.6, title, subtitle, note, legend_rows=2)

    last_value = float(history["index_value"].iloc[-1])
    x_hist = _x(history.index)
    x_last = x_hist[-1]
    x_fc = np.r_[x_last, _x(forecast.index)]

    def with_start(column: str, frame: pd.DataFrame = forecast) -> np.ndarray:
        """Колоната на прогнозата с последната наблюдавана стойност отпред."""
        return np.r_[last_value, frame[column].to_numpy(dtype=float)]

    band95 = ax.fill_between(x_fc, with_start("lo95"), with_start("hi95"),
                             color=BAND, alpha=0.12, linewidth=0, zorder=1)
    band80 = ax.fill_between(x_fc, with_start("lo80"), with_start("hi80"),
                             color=BAND, alpha=0.24, linewidth=0, zorder=1.2)
    ax.axvline(x_last, color=AXIS, linewidth=0.7, linestyle=(0, (1, 2)), zorder=1.5)
    ax.axhline(100, color=BASELINE, linewidth=0.8, zorder=2)

    # При дълъг ред точките с бял ореол се сливат и линията изглежда
    # прекъсната, затова над 30 седмици тя се изчертава без тях.
    dense = len(x_hist) > 30
    observed, = ax.plot(x_hist, history["index_value"].to_numpy(dtype=float),
                        color=MAIN, linewidth=1.8, marker=None if dense else "o",
                        markersize=3.4, markeredgecolor="white",
                        markeredgewidth=0.6, zorder=4)
    predicted, = ax.plot(x_fc, with_start("mean"), color=MAIN, linewidth=1.4,
                         linestyle=(0, (4, 2)), marker="o", markersize=3.6,
                         markerfacecolor="white", markeredgecolor=MAIN,
                         markeredgewidth=1.0, markevery=list(range(1, len(x_fc))),
                         zorder=4)
    handles = [observed, band80, predicted, band95]
    labels = ["Индекс на Jevons", "80% интервал на прогнозата", model_label,
              "95% интервал на прогнозата"]

    end = forecast.iloc[-1]
    end_labels = [(float(end["mean"]), INK, LABEL_SIZE),
                  (float(end["hi95"]), MUTED, LABEL_SIZE - 0.5),
                  (float(end["lo95"]), MUTED, LABEL_SIZE - 0.5)]
    values = list(history["index_value"]) + list(forecast["lo95"]) + list(forecast["hi95"])
    if with_reference:
        ref_line, = ax.plot(x_fc, with_start("mean", reference), color=NEUTRAL,
                            linewidth=1.0, linestyle=(0, (3, 2)), zorder=3)
        handles.append(ref_line)
        labels.append(reference_label or "Сравнителна прогноза")
        values += list(reference["mean"])
        end_labels.append((float(reference["mean"].iloc[-1]), MUTED, LABEL_SIZE))

    _annotate(ax, fmt_number(last_value, 2), (x_last, last_value), (0, 6))

    finite = [v for v in values + [100.0] if np.isfinite(v)]
    low, high = min(finite), max(finite)
    span = max(high - low, 0.1)
    ax.set_ylim(low - 0.12 * span, high + 0.15 * span)
    ax.yaxis.set_major_locator(_locator(6))
    ax.yaxis.set_major_formatter(_auto_formatter(ax.yaxis, min_decimals=2))
    ax.set_ylabel("Индекс (първа седмица = 100)")
    weeks = _all_weeks(list(history.index) + list(forecast.index))
    _week_axis(ax, weeks)
    # Вдясно се оставя място за надписите на крайните стойности. Те са с
    # постоянна ширина в инчове, поради което при по-дълъг ред мястото в
    # дни расте пропорционално на изобразения период.
    first, last = _x(weeks)[0], _x(weeks)[-1]
    axes_width = ax.get_position().width * FIG_WIDTH
    label_width = 0.5
    pad = max(12.0, label_width * (last - first + 4.2) / max(axes_width - label_width, 1.0))
    ax.set_xlim(first - 4.2, last + pad)
    _spread_end_labels(ax, x_fc[-1], end_labels)
    ax.text(x_last, 1.0, " прогноза", transform=ax.get_xaxis_transform(),
            ha="left", va="top", fontsize=NOTE_SIZE, color=MUTED)
    _legend_above(fig, ax, handles, labels, ncol=3 if with_reference else 2)
    return _save(fig, filename, output_dir)


def _spread_end_labels(ax, x, items, min_gap: float = 9.0) -> None:
    """
    Надписва крайните стойности вдясно от точката x, като раздалечава
    по вертикала надписите, които биха се застъпили.

    items е списък от (стойност, цвят, размер). Разстоянията се мерят в
    печатни пунктове, поради което функцията се извиква след като
    границите на осите са окончателни. Надписите се подреждат по
    стойност, а съседните, които са по-близо от min_gap, се обединяват
    в група. Всяка група се центрира около средното положение на своите
    точки и надписите в нея се разполагат през min_gap. Обединяването
    се повтаря, докато групите престанат да се застъпват. Така
    надписите, които нямат съсед наблизо, остават точно до своята
    точка, а редът на стойностите се запазва.
    """
    if not items:
        return
    to_points = 72.0 / ax.figure.dpi
    ys = [ax.transData.transform((x, value))[1] * to_points for value, _, _ in items]
    groups = [[i] for i in sorted(range(len(items)), key=lambda i: ys[i])]

    def bounds(group):
        center = float(np.mean([ys[i] for i in group]))
        half = (len(group) - 1) / 2 * min_gap
        return center - half, center + half

    merged = True
    while merged:
        merged, joined = False, [groups[0]]
        for group in groups[1:]:
            if bounds(group)[0] - bounds(joined[-1])[1] < min_gap:
                joined[-1] = joined[-1] + group
                merged = True
            else:
                joined.append(group)
        groups = joined

    for group in groups:
        bottom = bounds(group)[0]
        for k, i in enumerate(group):
            value, color, size = items[i]
            _annotate(ax, fmt_number(value, 2), (x, value),
                      (4, bottom + k * min_gap - ys[i]),
                      ha="left", va="center", color=color, size=size)


# ---------------------------------------------------------------------------
# Сравнение с официалната статистика
# ---------------------------------------------------------------------------

def plot_monthly_comparison(
    table: pd.DataFrame,
    series: dict[str, tuple[str, str, int]],
    title: str = "Месечно изменение на цените",
    filename: str = "monthly_comparison.png",
    output_dir: Path | None = None,
    subtitle: str | None = None,
    note: str | None = None,
) -> Path:
    """
    Групирани стълбици с месечното изменение по няколко показателя.

    Параметри:
      table   DataFrame, индексиран по месец във вида „ГГГГ-ММ“, с по
              една колона на показател, в проценти
      series  речник колона → (надпис в легендата, цвят, брой знаци след
              запетаята). Редът на речника е редът на стълбиците в
              групата. Знаците след запетаята следват източника, тоест
              два за индекса на системата и един за НСИ, който
              публикува изменението с точност до десета.

    Стълбиците на един месец стоят една до друга, така че разликата
    между онлайн индекса и официалната статистика се вижда направо.
    Нулевата линия отделя поскъпването от поевтиняването, а всяка
    стълбица носи стойността си със знак.
    """
    apply_thesis_style()
    fig, (ax,) = _figure(3.3, title, subtitle, note, bottom=0.36)
    if table.empty:
        log.warning("Таблицата за сравнение е празна — фигурата ще е без данни.")
        return _save(fig, filename, output_dir)

    months = list(table.index)
    centers = np.arange(len(months))
    count = len(series)
    width = min(0.8 / count, 0.26)
    handles, labels, values = [], [], []
    for i, (column, (label, color, decimals)) in enumerate(series.items()):
        offsets = centers + (i - (count - 1) / 2) * width
        data = table[column].to_numpy(dtype=float)
        bars = ax.bar(offsets, np.nan_to_num(data), width=width * 0.92,
                      color=color, zorder=2)
        handles.append(bars)
        labels.append(label)
        values += [v for v in data if np.isfinite(v)]
        for x, v in zip(offsets, data):
            if not np.isfinite(v):
                continue
            text = fmt_number(v, decimals, sign=True, percent=True)
            if v >= 0:
                _annotate(ax, text, (x, v), (0, 2), size=LABEL_SIZE - 0.5)
            else:
                _annotate(ax, text, (x, v), (0, -2.5), va="top", size=LABEL_SIZE - 0.5)

    ax.axhline(0, color=BASELINE, linewidth=0.8, zorder=3)
    reach = max([abs(v) for v in values] + [0.1])
    low = min(values + [0.0])
    high = max(values + [0.0])
    # Отдолу се оставя място за надписите на отрицателните стълбици,
    # които иначе биха се застъпили с надписите на месеците.
    ax.set_ylim(min(low - 0.3 * reach, -0.15 * reach), max(high * 1.3, 0.15 * reach))
    ax.yaxis.set_major_locator(_locator(6))
    ax.yaxis.set_major_formatter(_auto_formatter(ax.yaxis, percent=True))
    ax.set_ylabel("Месечно изменение")
    ax.set_xticks(centers)
    ax.set_xticklabels([f"{_MONTHS[int(m[5:7]) - 1]} {m[:4]}" for m in months])
    ax.tick_params(axis="x", length=0)
    ax.set_xlim(-0.6, len(months) - 0.4)
    _legend_above(fig, ax, handles, labels)
    return _save(fig, filename, output_dir)
