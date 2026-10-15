"""
make_figures.py
Възпроизводимо генериране на фигурите за дипломната работа.

Всяка фигура има собствена функция с явно изброени продукти и
обосновка на подбора в коментар. Всяко стартиране създава фигурите
наново, така че всеки резултат в документа може да бъде възстановен
точно, като скриптът се изпълни отново върху базата.

Разделение по платформи: всяка фигура представя точно една платформа
и статистиките на платформите не се смесват в едно изображение.
Причината е методологична. Всяка платформа има собствен календар на
събиране, собствен балансиран панел и собствен каталог, поради което
съвместното изобразяване би подвеждало към преки сравнения, които
данните не поддържат.

Надписи на фигурите: заглавието казва какво е изобразено, а
подзаглавието е едно кратко изречение с основния извод и числото, на
което той стъпва, например стойността на индекса в последната седмица
с доверителния ѝ интервал. Обяснението как е построена фигурата,
върху колко наблюдения стъпва и какво означават помощните елементи е в
бележката под чертожното поле, заедно с източника на данните.

Обща подготовка на данните (load_platform): наблюденията на всяка
платформа се зареждат веднъж и от тях се строят седмичната решетка,
матрицата, промоционалните флагове, календарът на събирането и при
стабилен асортимент балансираният панел. От панела се изключват
продуктите със сменена търговска единица (transform.exclude_unit_changes),
а изключените се записват в отделна таблица. Всички панелни фигури на
една платформа стъпват на един и същ, вече изчистен панел.

Специфика на Lidl: ротационният асортимент не оставя балансиран
панел, а в базата платформата има една единствена категория („Храни
и напитки“, както е структуриран сайтът), поради което нито панелните
показатели, нито категорийна разбивка са приложими. Затова Lidl се
описва с показатели без изискване за стабилен състав: структура на
ротацията (нови срещу повторени оферти по седмици), промоционална
интензивност върху наблюдаваните оферти и верижен кошничен индекс по
метода на съпоставените продукти. Седмиците с извличане в петък или
събота се отбелязват, защото тогава сайтът показва и офертите за
следващата седмица.

Таблица към всяка фигура: до всеки PNG файл се записва CSV файл със
същото име и с точните изобразени стойности. Така всяко число,
цитирано в текста, може да бъде проверено, а фигурата има свой
таблично четим двойник. Някои показатели нямат фигура и се записват
само като таблица, например изменчивостта на цената на продуктите и
дълбочината на отстъпките. Файловете са с разделител точка и запетая и
десетична запетая, поради което се отварят направо в Excel с
българските регионални настройки.

Изходна структура (в analysis_results/ в корена на проекта):
  tmarket_archive/   фигурите на T-Market. Данните на платформата са
      замразени след преустановяването на дейността ѝ, затова тези
      фигури се създават с изрична команда и не участват в седмичното
      изпълнение. В противен случай всяка седмична папка би съдържала
      идентични техни копия.
  result_<дата>/     фигурите на активните платформи. Датата е денят на
      последното извличане в базата (ISO 8601, UTC), а не денят на
      стартиране на скрипта. При седмичното изпълнение двете дати
      съвпадат, а при ръчно повторение върху същите данни фигурите се
      презаписват в същата папка, вместо да се появи нова папка с
      идентично съдържание и подвеждаща дата. По-старите папки се
      запазват като хронологичен архив за сравнение между седмиците.

Подборът на продуктите е ръчен и предварително мотивиран:
  - основни стоки (TMARKET_STAPLES, EBAG_STAPLES): представителни
    стоки с пълно присъствие през всички седмици. При двете платформи
    са подбрани едни и същи видове стоки (прясно мляко, яйца, ориз,
    брашно, олио), за да може поведението им да се съпостави. В eBag
    обикновеният хляб не попада в наблюдаваните категории, затова
    мястото му заема захарта;
  - продукти с промяна (TMARKET_CHANGES, EBAG_CHANGES): разпознаваеми
    стоки с РЕГИСТРИРАНА промяна на редовната цена, подбрани от всички
    продукти с промяна (candidate_products.py и анализът на промените).
    При eBag те идват от категориите, които движат общия индекс,
    и включват динята като пример за сезонна свежа стока. Изрично са
    изключени записите със смяна на търговската единица, които
    transform.exclude_unit_changes открива автоматично.

Модел ARIMA: оценява се за индекса на eBag, който е единственият
достатъчно дълъг хронологичен ред без пропуски. Моделът е в отделния
модул model.py, който единствен зависи от statsmodels. Ако
библиотеката липсва, фигурата се пропуска с предупреждение, а
останалите фигури се създават нормално.

Сравнение с официалната статистика: месечното изменение на
кошничния индекс се съпоставя с индекса на потребителските цени (ИПЦ)
и с хармонизирания индекс (ХИПЦ) на НСИ за храните. Официалните
стойности се пренасят на ръка от месечните прессъобщения във файла
analysis/reference/nsi_food_inflation.csv, като всеки ред сочи своя
източник. Таблицата се записва за всяка платформа с панел, а фигурата
се създава само при поне два съпоставими месеца. Затова при всеки нов
месец файлът трябва да бъде допълнен с данните на НСИ, за да влезе
месецът в сравнението.

Стартиране от корена на проекта:
    python analysis/make_figures.py            активните платформи (eBag, Lidl)
    python analysis/make_figures.py tmarket    архивът на T-Market
    python analysis/make_figures.py all        всичко наведнъж
"""

import logging
import re
import sys
from dataclasses import dataclass
from datetime import date, datetime, timezone
from functools import cached_property
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from analysis import charts, data_access, transform
from analysis.charts import fmt_number, fmt_period


log = logging.getLogger(__name__)

# Корен на архива с резултати — производен път по същата логика като
# DB_NAME в database.py и FIGURES_DIR в charts.py.
RESULTS_DIR = Path(__file__).resolve().parent.parent / "analysis_results"

NAMES = {"tmarket": "T-Market", "ebag": "eBag", "lidl": "Lidl"}
SITES = {"tmarket": "tmarketonline.bg", "ebag": "ebag.bg", "lidl": "lidl.bg"}

PANEL_THRESHOLD = 0.8      # праг на присъствие на балансирания панел
N_BOOT_INDEX = 1000        # повторни извадки за интервала на индекса
N_BOOT_CATEGORY = 2000     # повторни извадки за интервалите по категории
MIN_OVERLAP = 30           # минимален брой общи оферти за верижна връзка
REFERENCE_MODEL = ((0, 1, 0), "t")   # случайно блуждаене с дрейф

_WEEKDAYS = ["понеделник", "вторник", "сряда", "четвъртък", "петък",
             "събота", "неделя"]

# Основни стоки с пълно присъствие (10 от 10 седмици в T-Market и 15
# от 15 в eBag). Надписите са съкратени до ширината на малките графики.
TMARKET_STAPLES = {
    316: "Прясно мляко ВЕРЕЯ 3% 2 л",
    518: "Яйца BALTICOVO M 10 бр.",
    707: "Ориз FIORRE Класик 1 кг",
    192: "Хляб EXTRA LINE Добруджа 650 г",
    677: "Брашно СОФИЯ МЕЛ екстра 1 кг",
    1022: "Слънчогледово олио Клас 1 л",
}
EBAG_STAPLES = {
    7183: "Прясно мляко Верея Чудно 3,7%",
    7153: "Яйца Ангелов, свободни кокошки L",
    10797: "Ориз Krina Баланс",
    10309: "Брашно Топаз Мел Екстра тип 500",
    10717: "Слънчогледово олио Калиакра",
    10415: "Бяла захар Сладея Кристал",
}

# Продукти с регистрирана промяна на редовната цена. В T-Market първата
# графика е хляб без промяна, който служи за отправна линия.
TMARKET_CHANGES = {
    206: "Хляб СИМИД Добруджа 500 г",
    174: "Фини точени кори БЕЛЛА 400 г",
    2151: "Наденица ЛЕКИ Лионска 400 г",
    2335: "Минерална вода Михалково 1,5 л",
    1776: "Шоколад MILKA млечен 90 г",
    1303: "Вафла МОРЕНИ Maxx 49 г",
}
EBAG_CHANGES = {
    6953: "Био телешки бут, Дивата ферма",
    14011: "Газирана вода Михалково",
    10128: "Баница Софийска с масло и сирене",
    7717: "Краве сирене, ферма Земенея",
    11852: "Шоколад Lindt Lindor млечен",
    6234: "Диня",
}


# ---------------------------------------------------------------------------
# Изходни директории и таблици
# ---------------------------------------------------------------------------

def run_output_dir(as_of: date | None = None,
                   base_dir: Path = RESULTS_DIR) -> Path:
    """
    Създава и връща директорията analysis_results/result_<дата>.

    Датата е денят на последното извличане в данните (as_of). Ако не е
    подадена, се използва текущата дата в UTC, както в предишния
    вариант на скрипта.
    """
    day = as_of or datetime.now(timezone.utc).date()
    out_dir = base_dir / f"result_{day.isoformat()}"
    out_dir.mkdir(parents=True, exist_ok=True)
    return out_dir


def tmarket_archive_dir(base_dir: Path = RESULTS_DIR) -> Path:
    """
    Създава и връща постоянната директория analysis_results/tmarket_archive.

    Данните на T-Market са замразени, тъй като платформата преустанови
    дейност, поради което фигурите ѝ не се променят между изпълненията.
    """
    out_dir = base_dir / "tmarket_archive"
    out_dir.mkdir(parents=True, exist_ok=True)
    return out_dir


def _save_table(table: pd.DataFrame, figure_path: Path,
                name: str | None = None) -> Path:
    """
    Записва таблицата със стойностите зад фигурата до самата фигура.

    Разделителят е точка и запетая, а десетичният знак запетая, както
    очаква Excel с българските регионални настройки. Кодирането UTF-8
    със знак за поредност на байтовете (BOM) гарантира, че кирилицата
    се разпознава при отваряне с двукратно щракване.
    """
    path = figure_path.with_suffix(".csv") if name is None else figure_path.parent / name
    table = table.copy()
    # Колоните с цели числа, които са станали дробни заради липсващи
    # стойности при обединяването на таблици, се връщат към цели числа.
    for column in table.columns:
        values = table[column]
        if pd.api.types.is_float_dtype(values) and values.notna().any():
            finite = values.dropna()
            counts = str(column).startswith(("n_", "matched", "segment",
                                             "products_", "promo_weeks"))
            if counts and np.isfinite(finite).all() and (finite == finite.round()).all():
                table[column] = values.astype("Int64")
    # Таблица с поредна номерация вместо смислен индекс се записва без
    # него, за да няма безименна първа колона.
    keep_index = not isinstance(table.index, pd.RangeIndex)
    table.to_csv(path, sep=";", decimal=",", encoding="utf-8-sig",
                 float_format="%.4f", index=keep_index)
    return path


def _join(*sentences: str) -> str:
    """Свързва изреченията на една бележка, като пропуска празните."""
    return " ".join(s.strip() for s in sentences if s and s.strip())


def _quote(text: str) -> str:
    """Текст в български кавички „…“."""
    return f"„{text}“"


_CARDINAL = {1: "една", 2: "две", 3: "три", 4: "четири", 5: "пет", 6: "шест",
             7: "седем", 8: "осем", 9: "девет", 10: "десет"}
_DEFINITE = {2: "двете", 3: "трите", 4: "четирите", 5: "петте", 6: "шестте",
             7: "седемте", 8: "осемте", 9: "деветте", 10: "десетте"}


def _cardinal(n: int) -> str:
    """Числително с думи за малки бройки в женски род („пет“), иначе цифри."""
    return _CARDINAL.get(n, str(n))


def _definite(n: int) -> str:
    """Членувано числително за малки бройки („шестте“), иначе цифри („12-те“)."""
    return _DEFINITE.get(n, f"{n}-те")


# ---------------------------------------------------------------------------
# Обща подготовка на данните за една платформа
# ---------------------------------------------------------------------------

@dataclass
class PlatformData:
    """Всички структури, върху които стъпват фигурите на една платформа."""
    source: str
    obs: pd.DataFrame
    weekly: pd.DataFrame
    matrix: pd.DataFrame
    flags: pd.DataFrame
    calendar: pd.DataFrame
    panel_raw: pd.DataFrame | None = None
    panel: pd.DataFrame | None = None
    excluded: pd.DataFrame | None = None

    @property
    def name(self) -> str:
        return NAMES[self.source]

    @property
    def first_day(self) -> date:
        return self.obs["scraped_at"].min().date()

    @property
    def last_day(self) -> date:
        return self.obs["scraped_at"].max().date()

    @property
    def n_weeks(self) -> int:
        return int(self.matrix.shape[0])

    @cached_property
    def categories(self) -> pd.Series:
        """
        Водещата категория на всеки продукт (transform.leading_category).
        Изчислява се веднъж и се използва от всички фигури на платформата.
        """
        return transform.leading_category(transform.product_metadata(self.obs))

    def source_note(self, extra: str = "") -> str:
        """Бележка за източника с периода на събиране и броя седмици."""
        note = (f"Източник: собствени изчисления по данни от {SITES[self.source]}, "
                f"събрани {fmt_period(self.first_day, self.last_day)} "
                f"({self.n_weeks} седмици с наблюдения).")
        # Само обикновените интервали се слепват, а непрекъсваемите в
        # числата като „1 000“ остават, за да не се пренасят на два реда.
        return re.sub(r" {2,}", " ", f"{note} {extra}").strip()


def load_platform(source: str, with_panel: bool = True) -> PlatformData:
    """
    Зарежда наблюденията на една платформа и строи общите структури.

    При with_panel=True се строи и балансираният панел, от който се
    изключват продуктите със сменена търговска единица. Отчетът за
    изключените продукти се пази в excluded, обогатен с наименованията
    им, за да бъде записан като таблица.
    """
    obs = data_access.load_price_observations(sources=[source])
    weekly = transform.weekly_regular_prices(obs)
    data = PlatformData(
        source=source,
        obs=obs,
        weekly=weekly,
        matrix=transform.weekly_price_matrix(weekly),
        flags=transform.weekly_promo_flags(obs),
        calendar=transform.collection_calendar(obs),
    )
    if with_panel:
        data.panel_raw, _ = transform.balanced_panel(data.matrix, PANEL_THRESHOLD)
        data.panel, report = transform.exclude_unit_changes(data.panel_raw)
        names = transform.product_metadata(obs)["name"]
        data.excluded = report.assign(name=report["product_id"].map(names))
    return data


def _excluded_note(data: PlatformData) -> str:
    """Изречение за изключените продукти, ако има такива."""
    n = int(data.excluded["product_id"].nunique()) if data.excluded is not None else 0
    if not n:
        return ""
    noun = "продукт" if n == 1 else "продукта"
    return (f"От панела са изключени {n} {noun} с повече от двукратна промяна "
            "на редовната цена между две наблюдения, която отразява смяна на "
            "търговската единица, а не ценово движение.")


# ---------------------------------------------------------------------------
# Фигури на отделни продукти (T-Market и eBag)
# ---------------------------------------------------------------------------

def _summary(data: PlatformData) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Обобщение по продукт с промоционалните цени от последното наблюдение."""
    promo_prices = transform.weekly_promo_prices(data.obs)
    return transform.product_price_summary(data.weekly, promo_prices), promo_prices


def _product_table(rows: pd.DataFrame, labels: dict, data: PlatformData) -> pd.DataFrame:
    """
    Таблицата до фигурата с отделни продукти: надписът от фигурата
    (колона name) и наименованието, под което продуктът е записан в
    базата (колона name_in_db), за да може всяка графика да бъде
    проследена до източника.
    """
    names = transform.product_metadata(data.obs)["name"]
    return rows.assign(name=pd.Series(labels), name_in_db=names.reindex(rows.index))


def _change_text(row: pd.Series) -> str:
    """„2,04 → 2,16 EUR (+5,9%)“ за продукт с промяна на редовната цена."""
    change = (row["last_price"] / row["first_price"] - 1) * 100
    return (f"{fmt_number(row['first_price'], 2)} → "
            f"{fmt_number(row['last_price'], 2)} EUR "
            f"({fmt_number(change, 1, sign=True, percent=True)})")


def _promo_text(row: pd.Series, n_weeks: int) -> str:
    """„промоция в 4 седмици, отстъпка 19%“ или „без промоция“."""
    if not row["promo_weeks"]:
        return "без промоция"
    low, high = row["discount_min"], row["discount_max"]
    depth = (f"отстъпка {fmt_number(low, 0, percent=True)}"
             if round(low) == round(high) else
             f"средна отстъпка {fmt_number(row['discount_mean'], 0, percent=True)}")
    # Броят седмици с наблюдение се посочва само когато е по-малък от
    # периода, защото иначе повтаря бележката под фигурата.
    seen = "" if row["n_weeks"] == n_weeks else f" от {int(row['n_weeks'])}"
    weeks_word = "седмица" if int(row["promo_weeks"]) == 1 and not seen else "седмици"
    return f"промоция в {int(row['promo_weeks'])}{seen} {weeks_word}, {depth}"


def _fig_staples(data: PlatformData, products: dict[int, str], output_dir: Path,
                 extra_note: str = "") -> Path:
    """
    Основни стоки с пълно присъствие. Над всяка графика е промяната на
    редовната цена, ако има такава, иначе броят промоционални седмици и
    дълбочината на отстъпката.
    """
    summary, promo_prices = _summary(data)
    rows = summary.loc[list(products)]
    notes = {pid: (_change_text(row) if row["n_changes"] else _promo_text(row, data.n_weeks))
             for pid, row in rows.iterrows()}

    unchanged = int((rows["n_changes"] == 0).sum())
    group = f"{_definite(len(rows))} стоки"
    if unchanged == len(rows):
        subtitle = f"Нито една от {group} не променя редовната си цена"
    elif unchanged:
        verb = "променя" if unchanged == 1 else "променят"
        subtitle = (f"{_cardinal(unchanged).capitalize()} от {group} не {verb} "
                    "редовната си цена")
    else:
        subtitle = f"Всяка от {group} променя редовната си цена поне веднъж"
    subtitle += f" за {data.n_weeks} седмици"
    promoted = rows[rows["promo_weeks"] > 0]
    if len(promoted):
        low, high = promoted["discount_min"].min(), promoted["discount_max"].max()
        span = (f"от {fmt_number(low, 0)}% до {fmt_number(high, 0)}%"
                if round(low) != round(high) else f"от {fmt_number(low, 0)}%")
        subtitle += (f", а промоция има само една от тях, с отстъпка {span}."
                     if len(promoted) == 1 else
                     f", а промоциите дават отстъпка {span}.")
    else:
        subtitle += ", а промоции няма."

    path = charts.plot_price_trajectories(
        data.weekly, product_ids=list(products), labels=products,
        promo_prices=promo_prices, panel_notes=notes,
        title=f"Редовни и промоционални цени на основни стоки в {data.name}",
        subtitle=subtitle,
        note=data.source_note(_join(
            "Над всяка графика е посочена промяната на редовната цена или, ако "
            "такава няма, броят промоционални седмици и дълбочината на отстъпката.",
            "Промоционалната цена е показана само за сравнение и не участва в "
            "изчисляването на индексите.", extra_note)),
        filename=f"{data.source}_staples.png", output_dir=output_dir,
    )
    _save_table(_product_table(rows, products, data), path)
    return path


def _fig_changes(data: PlatformData, products: dict[int, str], output_dir: Path,
                 extra_note: str = "") -> Path:
    """
    Продукти с регистрирана промяна на редовната цена: как изглеждат
    действителните корекции, тоест редки и стъпаловидни при
    пакетираните стоки и чести при пресните.
    """
    summary, promo_prices = _summary(data)
    rows = summary.loc[list(products)]
    notes = {pid: (_change_text(row) if row["n_changes"] else "без промяна, за сравнение")
             for pid, row in rows.iterrows()}

    changed = rows[rows["n_changes"] > 0]
    counts = changed["n_changes"].astype(int)
    if len(counts) and counts.max() == 1:
        subtitle = ("Всеки от продуктите с промяна сменя редовната си цена само "
                    f"веднъж за {data.n_weeks} седмици.")
    elif len(counts) and (counts == 1).sum() * 2 >= len(counts):
        busiest = counts.idxmax()
        subtitle = ("Повечето продукти сменят редовната си цена само веднъж, а при "
                    f"{_quote(products[busiest])} тя се сменя {counts.max()} пъти "
                    f"за {data.n_weeks} седмици.")
    else:
        subtitle = (f"Продуктите сменят редовната си цена между {counts.min()} и "
                    f"{counts.max()} пъти за {data.n_weeks} седмици.")

    path = charts.plot_price_trajectories(
        data.weekly, product_ids=list(products), labels=products,
        promo_prices=promo_prices, panel_notes=notes,
        title=f"Продукти с промяна на редовната цена в {data.name}",
        subtitle=subtitle,
        note=data.source_note(_join(
            "Над всяка графика е посочена цената в първата и в последната седмица.",
            extra_note)),
        filename=f"{data.source}_changes.png", output_dir=output_dir,
    )
    _save_table(_product_table(rows, products, data), path)
    return path


def fig_tmarket_staples(data: PlatformData, output_dir: Path) -> Path:
    """
    Основни стоки в T-Market: редовната цена е неподвижна през целия
    период, а промоционалните седмици са чести, тоест ценовата
    активност тече през промоционалния канал.
    """
    path = _fig_staples(data, TMARKET_STAPLES, output_dir)
    # Името на файла остава tmarket_staples.png, както в текста.
    return path


def fig_tmarket_changes(data: PlatformData, output_dir: Path) -> Path:
    """
    Продукти с регистрирана промяна в T-Market. Подбор: разпознаваеми
    стоки от групите с най-много промени (колбаси, захарни изделия,
    напитки, хлебни изделия), плюс една неподвижна основна стока
    (хляб) като отправна линия.
    """
    return _fig_changes(data, TMARKET_CHANGES, output_dir, extra_note=(
        "Първата графика показва за сравнение хляб без промяна, а празнината в "
        "последната графика е седмица, в която продуктът не е наблюдаван."))


def fig_ebag_staples(data: PlatformData, output_dir: Path) -> Path:
    """
    Основни стоки в eBag, от същите видове като при T-Market. Повечето
    имат неподвижна редовна цена, което съответства на дела на
    непроменените продукти в панела.
    """
    return _fig_staples(data, EBAG_STAPLES, output_dir, extra_note=(
        "eBag не посочва разфасовката в наименованието на продукта, а "
        "обикновеният хляб не попада в наблюдаваните категории, затова мястото "
        "му заема захарта."))


def fig_ebag_changes(data: PlatformData, output_dir: Path) -> Path:
    """
    Продукти с промяна в eBag от категориите, които движат общия индекс
    (месо, напитки, замразени храни, млечни продукти, сладко и солено),
    и динята като пресен сезонен продукт с многократни промени.
    """
    return _fig_changes(data, EBAG_CHANGES, output_dir, extra_note=(
        "eBag не посочва разфасовката в наименованието на продукта."))


# ---------------------------------------------------------------------------
# Панелни фигури (T-Market и eBag)
# ---------------------------------------------------------------------------

def fig_basket_index(data: PlatformData, output_dir: Path) -> Path:
    """
    Кошничен индекс на Jevons върху изчистения балансиран панел с 95%
    доверителен интервал. Ако изключването на продукти със сменена
    единица променя индекса, неизчистеният вариант се изчертава като
    сравнителна пунктирана линия, така че ефектът е видим.
    """
    idx = transform.basket_index(data.panel).join(
        transform.basket_index_ci(data.panel, n_boot=N_BOOT_INDEX))
    raw = transform.basket_index(data.panel_raw)
    end, low, high = idx["index_value"].iloc[-1], idx["ci_low"].iloc[-1], idx["ci_high"].iloc[-1]

    reference = None
    n_excluded = int(data.excluded["product_id"].nunique())
    if n_excluded and not np.allclose(raw["index_value"], idx["index_value"]):
        noun = "продукт" if n_excluded == 1 else "продукта"
        reference = (f"Без изключването на {n_excluded} {noun} със сменена "
                     "търговска единица", raw)

    subtitle = (f"В последната седмица стойността е {fmt_number(end, 2)} при 95% "
                f"доверителен интервал от {fmt_number(low, 2)} до {fmt_number(high, 2)}.")
    note = data.source_note(_join(
        f"Индексът на Jevons обобщава редовните цени на "
        f"{fmt_number(data.panel.shape[1])} продукта, наблюдавани в поне "
        f"{fmt_number(PANEL_THRESHOLD * 100)}% от седмиците, като първата седмица "
        "е база 100.",
        _excluded_note(data),
        "Доверителният интервал е изчислен по метода на повторните извадки "
        f"(бутстрап) с {fmt_number(N_BOOT_INDEX)} извадки от продуктите на панела."))
    path = charts.plot_basket_index(
        {"Индекс на Jevons": idx},
        title=f"Кошничен ценови индекс на {data.name}",
        subtitle=subtitle, note=note, reference=reference,
        filename=f"{data.source}_basket_index.png", output_dir=output_dir,
    )
    table = idx.join(raw["index_value"].rename("index_value_without_exclusion"))
    _save_table(table, path)
    _save_table(transform.index_sensitivity(data.matrix), path,
                f"{data.source}_index_sensitivity.csv")
    if len(data.excluded):
        _save_table(data.excluded, path, f"{data.source}_excluded_unit_changes.csv")
    return path


def _unchanged_range(diff: pd.DataFrame) -> str:
    """Интервалът на дела без промяна, например „между 96,7% и 99,8%“."""
    share = diff["share_unchanged"] * 100
    return (f"между {fmt_number(share.min(), 1, percent=True)} и "
            f"{fmt_number(share.max(), 1, percent=True)}")


def _peak_week_note(data: PlatformData, diff: pd.DataFrame) -> str:
    """
    Изречение за седмицата с най-много промени: посоката, която
    преобладава в нея, и двете категории с най-много такива промени.
    Така най-високата стълбица на фигурата получава обяснение, без
    читателят да търси в таблиците.
    """
    total = diff["n_up"] + diff["n_down"]
    if total.empty or total.max() == 0:
        return ""
    week = total.idxmax()
    falling = diff.loc[week, "n_down"] >= diff.loc[week, "n_up"]
    count = int(diff.loc[week, "n_down" if falling else "n_up"])
    kind = "поевтинявания" if falling else "поскъпвания"

    magnitudes = transform.price_change_magnitudes(data.panel)
    in_week = magnitudes[magnitudes["week"] == week]
    in_week = in_week[in_week["change_pct"] < 0] if falling else in_week[in_week["change_pct"] > 0]
    top = in_week["product_id"].map(data.categories).value_counts().head(2)

    scraped = data.calendar.loc[week, "last_day"] if week in data.calendar.index else week
    when = f"{week:%d.%m}"
    if scraped != week:
        when += f" (извличане на {scraped:%d.%m})"
    groups = " и ".join(f"„{name}“ ({n})" for name, n in top.items())
    where = "в категориите" if len(top) > 1 else "в категорията"
    return (f"Най-много промени има в седмицата от {when} с {count} {kind}, "
            f"главно {where} {groups}.")


def fig_change_direction(data: PlatformData, output_dir: Path) -> Path:
    """
    Посока на седмичната промяна в брой продукти, огледално около
    нулевата линия. Неподвижното мнозинство се посочва в бележката като
    дял, тъй като в абсолютен брой то би смалило действителните
    промени до невидими ивици.
    """
    diff = transform.price_change_diffusion(data.panel)
    subtitle = (f"За целия период са регистрирани {fmt_number(diff['n_up'].sum())} "
                f"поскъпвания и {fmt_number(diff['n_down'].sum())} поевтинявания "
                "на редовната цена.")
    note = data.source_note(_join(
        f"Показан е броят продукти от панела ({fmt_number(data.panel.shape[1])}), "
        "чиято редовна цена е по-висока или по-ниска от цената им в предходната "
        f"седмица. Без промяна остават {_unchanged_range(diff)} от сравнимите продукти.",
        _peak_week_note(data, diff),
        "Сравняват се само продукти с цена и в двете съседни седмици."))
    path = charts.plot_change_direction(
        diff,
        title=f"Посока на седмичните промени на редовната цена, {data.name}",
        subtitle=subtitle, note=note,
        filename=f"{data.source}_change_direction.png", output_dir=output_dir,
    )
    _save_table(diff, path)
    return path


def fig_diffusion(data: PlatformData, output_dir: Path) -> Path:
    """
    Дифузия на промените като дял от сравнимите продукти. Фигурата е
    двойникът в дялове на fig_change_direction и се запазва за T-Market
    заради съпоставимост с по-ранния текст.
    """
    diff = transform.price_change_diffusion(data.panel)
    changed = (diff["share_up"] + diff["share_down"]) * 100
    subtitle = (f"Най-широко разпространени са промените в седмицата от "
                f"{changed.idxmax():%d.%m}, когато засягат "
                f"{fmt_number(changed.max(), 2, percent=True)} от сравнимите продукти.")
    note = data.source_note(_join(
        "Показан е делът на продуктите от панела, чиято редовна цена е по-висока "
        "или по-ниска от цената им в предходната седмица. Без промяна остават "
        f"{_unchanged_range(diff)} от сравнимите продукти.",
        "Сравняват се само продукти с цена и в двете съседни седмици."))
    path = charts.plot_diffusion(
        diff,
        title=f"Дифузия на промените на редовната цена, {data.name}",
        subtitle=subtitle, note=note,
        filename=f"{data.source}_diffusion.png", output_dir=output_dir,
    )
    _save_table(diff, path)
    return path


def fig_change_distribution(data: PlatformData, output_dir: Path) -> Path:
    """
    Разпределение на размера на регистрираните промени. Фигурата допълва
    посоката с мащаба и показва дали движенията са дребни закръгления
    или действителни ценови корекции.
    """
    magnitudes = transform.price_change_magnitudes(data.panel)
    distribution = transform.change_distribution(magnitudes)
    within = distribution.loc[(distribution["lower"] >= -10)
                              & (distribution["upper"] <= 10), "share"].sum() * 100
    subtitle = ("Медианата на абсолютната промяна е "
                f"{fmt_number(magnitudes['change_pct'].abs().median(), 1, percent=True)}, "
                f"а {fmt_number(within, 0, percent=True)} от промените са между "
                "−10% и +10%.")
    note = data.source_note(_join(
        f"Разпределени са всички {fmt_number(len(magnitudes))} промени на редовната "
        "цена между съседни седмици.",
        "Интервалите включват горната си граница, например (2; 5] обхваща "
        "промените над 2% до 5% включително."))
    path = charts.plot_change_distribution(
        distribution,
        title=f"Размер на промените на редовната цена, {data.name}",
        subtitle=subtitle, note=note,
        filename=f"{data.source}_change_distribution.png", output_dir=output_dir,
    )
    _save_table(distribution, path)
    _save_table(magnitudes, path, f"{data.source}_price_changes.csv")
    return path


def fig_category_change(data: PlatformData, output_dir: Path) -> Path:
    """
    Категорийна разбивка на ценовия индекс. Общият индекс обобщава
    цялата кошница в едно число и скрива различията между продуктовите
    групи, докато разбивката показва кои категории движат резултата.
    Категорията се свежда до водещото си ниво, защото пълният път през
    каталога дава стотици отделни стойности.
    """
    changes = transform.category_change(data.panel, data.categories,
                                        n_boot=N_BOOT_CATEGORY)
    total = transform.basket_index(data.panel)["index_value"].iloc[-1] - 100
    reliable = changes[(changes["ci_low"] > 0) | (changes["ci_high"] < 0)]
    largest = changes["change_pct"].abs().idxmax()
    subtitle = (f"Най-голямо е изменението при {_quote(largest)} "
                f"({fmt_number(changes.loc[largest, 'change_pct'], 2, sign=True, percent=True)}), "
                f"а надеждно се отличава от нулата при {len(reliable)} от "
                f"{len(changes)} категории.")
    note = data.source_note(_join(
        "Показано е изменението на индекса на Jevons от първата до последната "
        "седмица за всяка водеща категория на каталога, като в скоби е броят "
        "продукти от панела.",
        "Отсечките са 95% доверителни интервали по метода на повторните извадки с "
        f"{fmt_number(N_BOOT_CATEGORY)} извадки в рамките на всяка категория, а "
        "категориите в по-светъл тон имат интервал, който включва нулата."))
    path = charts.plot_category_change(
        changes,
        title=f"Изменение на цените по категории, {data.name}",
        subtitle=subtitle, note=note, total_change=total,
        filename=f"{data.source}_category_change.png", output_dir=output_dir,
    )
    _save_table(changes, path)
    return path


def fig_category_trends(data: PlatformData, output_dir: Path) -> Path:
    """
    Категориите във времето: индексът на всяка водеща категория седмица
    по седмица, с доверителна ивица и с общия индекс за сравнение.
    Фигурата показва дали изменението на категорията е равномерно, с
    една стъпка или се обръща по пътя, което category_change не може
    да покаже, защото свежда всяка категория до едно число.
    """
    categories = data.categories
    trends = transform.category_trends(data.panel, categories, n_boot=N_BOOT_INDEX)
    overall = transform.basket_index(data.panel)
    changes = transform.category_change(data.panel, categories)
    order = list(changes.sort_values("change_pct", ascending=False).index)
    notes = {name: (f"{fmt_number(row['change_pct'], 2, sign=True, percent=True)}, "
                    f"{fmt_number(row['n_products'])} продукта")
             for name, row in changes.iterrows()}

    # Най-неравномерната категория е тази с най-голямо разсейване на
    # седмичните изменения на индекса ѝ.
    volatility = (trends.sort_values("week").groupby("category")["index_value"]
                  .apply(lambda s: np.log(s).diff().std()))
    largest = changes["change_pct"].abs().idxmax()
    shaky = volatility.idxmax()
    lead = (f"Най-голямо е изменението при {_quote(largest)} "
            f"({fmt_number(changes.loc[largest, 'change_pct'], 2, sign=True, percent=True)})")
    subtitle = (f"{lead}, където цените се колебаят и най-силно." if shaky == largest
                else f"{lead}, а най-силно се колебаят цените в {_quote(shaky)}.")
    note = data.source_note(_join(
        "Всяка графика показва индекса на Jevons за продуктите от панела в една "
        "водеща категория, с база 100 в първата седмица и обща вертикална скала.",
        "Сивата прекъсната линия е общият индекс, а ивицата е 95% доверителен "
        "интервал по метода на повторните извадки с "
        f"{fmt_number(N_BOOT_INDEX)} извадки в рамките на категорията. Ивица, "
        "която излиза извън полето, означава голяма неопределеност."))
    path = charts.plot_category_trends(
        trends, overall, order=order, panel_notes=notes,
        title=f"Динамика на цените по категории, {data.name}",
        subtitle=subtitle, note=note,
        filename=f"{data.source}_category_trends.png", output_dir=output_dir,
    )
    _save_table(trends, path)
    return path


def fig_promo_intensity(data: PlatformData, output_dir: Path) -> Path:
    """
    Промоционална интензивност: делът на продуктите от панела с
    промоционална цена по седмици. Документира канала, през който тече
    ценовата активност при почти неподвижни редовни цени.
    """
    intensity = transform.promo_intensity(data.flags, data.panel)
    share = intensity["share_promo"] * 100
    subtitle = (f"Средно {fmt_number(share.mean(), 1, percent=True)} от продуктите "
                f"са в промоция, а седмичният дял е между "
                f"{fmt_number(share.min(), 1, percent=True)} и "
                f"{fmt_number(share.max(), 1, percent=True)}.")
    extra = ""
    if (data.calendar["n_days"] > 1).any():
        extra = ("При седмица с повече от едно извличане се използва "
                 "последното, както и за редовната цена.")
    note = data.source_note(_join(
        "Делът е изчислен спрямо наблюдаваните през седмицата продукти от панела.",
        extra))
    path = charts.plot_promo_intensity(
        intensity,
        label="Дял на продуктите с промоционална цена",
        title=f"Промоционална интензивност, {data.name}",
        subtitle=subtitle, note=note,
        filename=f"{data.source}_promo_intensity.png", output_dir=output_dir,
    )
    _save_table(intensity, path)
    return path


# ---------------------------------------------------------------------------
# Описателна статистика
# ---------------------------------------------------------------------------

def fig_price_distribution(data: PlatformData, output_dir: Path) -> Path:
    """
    Описателна статистика на цените: равнището и разсейването на
    редовните цени по категории в последната седмица (фигура и
    таблица), изменчивостта на цената на всеки продукт във времето и
    дълбочината на отстъпките (само таблици).

    Равнището се описва за цялото наблюдавано предложение през
    седмицата, а изменчивостта и отстъпките за изчистения панел, за да
    са съгласувани с индекса и промоционалната интензивност.
    """
    categories = data.categories
    week = data.weekly["week"].max()
    stats = transform.price_level_statistics(data.weekly, categories, week)
    total = stats.loc[transform.TOTAL_LABEL]
    subtitle = (f"Медианната цена е {fmt_number(total['median'], 2)} евро, а "
                f"половината от продуктите струват между {fmt_number(total['q1'], 2)} "
                f"и {fmt_number(total['q3'], 2)} евро.")
    note = data.source_note(_join(
        f"Описани са всички {fmt_number(total['n_products'])} продукта с редовна "
        f"цена в седмицата от {week:%d.%m}.",
        "Кутията обхваща средните 50% от цените, чертата в нея е медианата, "
        "ромбът е средната цена, а мустаците стигат от 5-ия до 95-ия процентил. "
        "Числото вдясно е медианната цена, а скалата е логаритмична."))
    path = charts.plot_price_distribution(
        stats,
        title=f"Разпределение на редовните цени по категории, {data.name}",
        subtitle=subtitle, note=note, total_label=transform.TOTAL_LABEL,
        filename=f"{data.source}_price_distribution.png", output_dir=output_dir,
    )
    _save_table(stats, path)
    _save_table(transform.price_variability(data.panel, categories), path,
                f"{data.source}_price_variability.csv")
    _save_table(transform.discount_depth(transform.weekly_promo_prices(data.obs),
                                         data.panel, categories),
                path, f"{data.source}_discount_depth.csv")
    return path


def tables_lidl_statistics(data: PlatformData, output_dir: Path) -> None:
    """
    Описателна статистика за Lidl, само като таблици. Платформата има
    една категория, поради което фигура с кутии по категории би
    съдържала една кутия. Изменчивостта на цената във времето не се
    изчислява, защото при Lidl всяка оферта е отделен продукт с
    фиксирана цена и показателят би бил нулев по построение.
    Отстъпките се описват спрямо всички наблюдавани оферти.
    """
    categories = data.categories
    stats = transform.price_level_statistics(data.weekly, categories)
    base = output_dir / f"{data.source}_price_statistics.png"
    _save_table(stats, base)
    _save_table(transform.discount_depth(transform.weekly_promo_prices(data.obs),
                                         data.matrix, categories),
                base, f"{data.source}_discount_depth.csv")


# ---------------------------------------------------------------------------
# Модел ARIMA (eBag)
# ---------------------------------------------------------------------------

def fig_arima(data: PlatformData, output_dir: Path) -> Path | None:
    """
    Модел ARIMA на кошничния индекс и прогноза за четири седмици.

    Изборът на модел е автоматичен (model.fit_index_model). Ако
    изборът падне върху модел без дрейф, моделът с дрейф се изчертава
    за сравнение, защото той продължава средния седмичен ръст и
    показва другия възможен прочит на тенденцията. Ако редът е
    прекалено къс или statsmodels липсва, фигурата се пропуска с
    предупреждение.
    """
    try:
        from analysis import model
    except ImportError as exc:
        log.warning("Моделът ARIMA е пропуснат, защото липсва statsmodels: %s", exc)
        return None

    index = transform.basket_index(data.panel)
    chosen = model.fit_index_model(index)
    if chosen is None:
        return None
    reference = None
    if (chosen.order, chosen.trend) != REFERENCE_MODEL:
        reference = model.fit_index_model(index, order=REFERENCE_MODEL[0],
                                          trend=REFERENCE_MODEL[1])

    last = chosen.forecast.iloc[-1]
    subtitle = (f"Прогнозата за седмицата от {chosen.forecast.index[-1]:%d.%m} е "
                f"{fmt_number(last['mean'], 2)} при 95% интервал от "
                f"{fmt_number(last['lo95'], 2)} до {fmt_number(last['hi95'], 2)}.")

    with_drift = reference if reference is not None else chosen
    p_drift = with_drift.summary()["drift_p_value"]
    drift_sentence = (
        "Моделът с дрейф продължава средния седмичен ръст от "
        f"{fmt_number(with_drift.drift, 3)} пункта, около "
        f"{fmt_number(with_drift.drift_annual, 2, percent=True)} годишно, който "
        + ("не е статистически значим" if p_drift > 0.05 else "е статистически значим")
        + f" (p = {fmt_number(p_drift, 2)}).")
    mae_model, mae_naive = chosen.backtest["mae_model"], chosen.backtest["mae_naive"]
    if np.isfinite(mae_model) and abs(mae_model - mae_naive) < 1e-9:
        backtest_sentence = (
            f"При проверка върху последните {chosen.backtest['holdout']} седмици "
            f"средната абсолютна грешка е {fmt_number(mae_model, 2)} пункта, колкото "
            "на наивната прогноза, с която избраният модел съвпада.")
    elif np.isfinite(mae_model):
        backtest_sentence = (
            f"При проверка върху последните {chosen.backtest['holdout']} седмици "
            f"средната абсолютна грешка е {fmt_number(mae_model, 2)} пункта срещу "
            f"{fmt_number(mae_naive, 2)} за наивната прогноза.")
    else:
        backtest_sentence = ""
    note = data.source_note(_join(
        f"Моделът {chosen.name} е избран по коригирания информационен критерий на "
        f"Акаике (AICc) сред {len(chosen.selection)} оценени модела.",
        drift_sentence, backtest_sentence,
        "Сезонна компонента не е оценена, защото за нея са нужни поне "
        f"{chosen.seasonal_required} седмични наблюдения, а наличните са {chosen.n_obs}."))

    path = charts.plot_arima_forecast(
        chosen.history, chosen.forecast,
        model_label=f"Прогноза, {chosen.name}",
        reference=reference.forecast if reference is not None else None,
        reference_label=f"Прогноза, {reference.name}" if reference is not None else None,
        title=f"Модел ARIMA и прогноза на кошничния индекс, {data.name}",
        subtitle=subtitle, note=note,
        filename=f"{data.source}_arima_forecast.png", output_dir=output_dir,
    )

    table = chosen.history[["index_value"]].join(
        chosen.forecast[["mean", "lo80", "hi80", "lo95", "hi95"]].add_prefix("forecast_"),
        how="outer")
    if reference is not None:
        table = table.join(reference.forecast[["mean"]].rename(
            columns={"mean": "reference_mean"}), how="outer")
    _save_table(table, path)

    selection = chosen.selection.assign(
        order=chosen.selection["order"].apply(lambda o: "({},{},{})".format(*o)))
    _save_table(selection, path, f"{data.source}_arima_models.csv")

    summaries = {"избран": chosen.summary()}
    if reference is not None:
        summaries["сравнителен"] = reference.summary()
    summary = pd.DataFrame.from_dict(summaries, orient="index")
    summary["index_change_pct"] = index["index_value"].iloc[-1] - 100
    summary["index_change_annualized_pct"] = transform.annualized_change(index)
    summary.index.name = "role"
    _save_table(summary, path, f"{data.source}_arima_summary.csv")
    return path


# ---------------------------------------------------------------------------
# Сравнение с официалната статистика
# ---------------------------------------------------------------------------

def fig_official_comparison(data: PlatformData, output_dir: Path,
                            min_months: int = 2, ongoing: bool = True) -> Path | None:
    """
    Месечното изменение на кошничния индекс срещу официалния ИПЦ и ХИПЦ
    на НСИ за групата „Хранителни продукти и безалкохолни напитки“.

    Таблицата се записва винаги, а фигурата само когато има поне
    min_months съпоставими месеца, тоест пълни месеци на платформата,
    за които НСИ вече е публикувал данни. При T-Market съпоставимият
    месец е един, поради което за нея се записва само таблицата.
    Параметърът ongoing казва дали събирането продължава. При архива на
    T-Market то е приключило и последният месец не чака повече данни
    (transform.monthly_index_change).
    """
    try:
        official = data_access.load_official_inflation()
    except FileNotFoundError as exc:
        log.warning("Сравнението с НСИ е пропуснато: %s", exc)
        return None

    index = transform.basket_index(data.panel)
    monthly = transform.monthly_index_change(index, data.calendar, ongoing=ongoing)
    table = monthly.join(official, how="left")
    base = output_dir / f"{data.source}_official_comparison.png"
    _save_table(table, base)

    comparable = table[table["change_pct"].notna() & table["cpi_food_mom"].notna()]
    if len(comparable) < min_months:
        log.info("Сравнението с НСИ за %s има %d съпоставими месеца, затова е "
                 "записана само таблицата.", data.name, len(comparable))
        return None

    latest = comparable.iloc[-1]
    month = charts._MONTHS[int(comparable.index[-1][5:7]) - 1]
    subtitle = (f"През {month} индексът на {data.name} се изменя с "
                f"{fmt_number(latest['change_pct'], 2, sign=True, percent=True)}, а "
                "храните в индекса на потребителските цени на НСИ с "
                f"{fmt_number(latest['cpi_food_mom'], 1, sign=True, percent=True)}.")
    final = (comparable["release"] == "окончателни данни").all()
    note = data.source_note(_join(
        "НСИ, прессъобщения „Инфлация и индекси на потребителските цени“, "
        + ("окончателни данни." if final else "включително експресни оценки."),
        "Месечното изменение на онлайн индекса сравнява средните седмични "
        "стойности в два последователни месеца, като месецът се определя от "
        "датата на извличане. Сравняват се само месеци с поне "
        f"{transform.MIN_WEEKS_PER_MONTH} седмични стойности.",
        "Онлайн индексът следи без тегла само редовните цени в един магазин и "
        "включва алкохолните напитки, докато НСИ обхваща всички търговски канали, "
        "отчита промоционалните цени и претегля продуктите по разходите на "
        "домакинствата."))
    series = {
        "change_pct": (f"{data.name}, редовни цени", charts.MAIN, 2),
        "cpi_food_mom": ("НСИ, ИПЦ, храни", charts.NEUTRAL, 1),
        "hicp_food_mom": ("НСИ, ХИПЦ, храни", charts.BASELINE, 1),
    }
    return charts.plot_monthly_comparison(
        comparable, series,
        title=f"Месечно изменение на цените на храните, {data.name} и НСИ",
        subtitle=subtitle, note=note,
        filename=base.name, output_dir=output_dir,
    )


# ---------------------------------------------------------------------------
# Фигури на Lidl
# ---------------------------------------------------------------------------

def _advance_offer_weeks(data: PlatformData) -> pd.DataFrame:
    """
    Седмиците с извличане в петък, събота или неделя, когато сайтът на
    Lidl вече показва и офертите за следващата седмица.
    """
    calendar = data.calendar
    return calendar[calendar["weekdays"].apply(lambda days: any(d >= 4 for d in days))]


def _advance_offer_note(data: PlatformData) -> str:
    """Бележка, която назовава седмиците с предварително видими оферти."""
    weeks = _advance_offer_weeks(data)
    if weeks.empty:
        return ""
    labels = [f"{week:%d.%m}" for week in weeks.index]
    days = [f"{_WEEKDAYS[d.weekday()]} {d:%d.%m}" for d in weeks["last_day"]]
    if len(labels) == 1:
        return (f"* В седмицата от {labels[0]} извличането е в {days[0]}, когато "
                "сайтът вече показва и офертите за следващата седмица.")
    return (f"* В седмиците от {', '.join(labels[:-1])} и {labels[-1]} "
            f"извличането е съответно в {', '.join(days[:-1])} и в {days[-1]}, "
            "когато сайтът вече показва и офертите за следващата седмица.")


def _missing_weeks_note(data: PlatformData) -> str:
    """Бележка за седмиците без извличане в рамките на периода."""
    weeks = charts._all_weeks(data.matrix.index)
    present = set(data.matrix.index)
    missing = [w for w in weeks if w not in present]
    if not missing:
        return ""
    listed = ", ".join(f"{w:%d.%m}" for w in missing)
    noun = "Седмицата" if len(missing) == 1 else "Седмиците"
    verb = "липсва" if len(missing) == 1 else "липсват"
    return f"{noun} от {listed} {verb}, защото в {'нея' if len(missing) == 1 else 'тях'} не е извършено извличане."


def fig_lidl_assortment(data: PlatformData, output_dir: Path) -> Path:
    """
    Структура на ротационния асортимент на Lidl: общият брой
    наблюдавани оферти по седмици, разделен на вече наблюдавани и нови
    за периода. Фигурата е визуалната обосновка защо панелните
    показатели не са приложими за платформата.
    """
    assortment = transform.weekly_assortment(data.weekly)
    later = assortment.iloc[1:]
    all_new = int((later["n_repeated"] == 0).sum())
    subtitle = (f"В {all_new} от {len(later)} седмици след първата всички "
                "наблюдавани оферти са нови.")
    flagged = list(_advance_offer_weeks(data).index)
    note = data.source_note(_join(
        "Показан е броят наблюдавани продуктови страници (оферти), разделени на "
        "вече наблюдавани в предходна седмица и нови за периода. Повторените "
        f"никога не надхвърлят {fmt_number(later['n_repeated'].max())}.",
        _advance_offer_note(data),
        "Затова броят на офертите в тези седмици е завишен, а в следващата "
        "седмица няма нови оферти." if flagged else "",
        _missing_weeks_note(data)))
    path = charts.plot_weekly_assortment(
        assortment,
        label_new="Нови за периода оферти",
        label_repeated="Наблюдавани и в предходна седмица",
        title="Обновяване на асортимента на Lidl по седмици",
        subtitle=subtitle, note=note,
        flagged_weeks=flagged,
        filename="lidl_assortment.png", output_dir=output_dir,
    )
    _save_table(assortment.join(data.calendar[["n_days", "first_day", "last_day"]]), path)
    return path


def fig_lidl_basket_index(data: PlatformData, output_dir: Path) -> Path:
    """
    Верижен кошничен индекс за Lidl по метода на съпоставените продукти.

    Обичайният кошничен индекс стъпва на балансиран панел, а Lidl не
    оставя такъв, защото нито един продукт не достига дори една трета
    присъствие в наблюдаваните седмици. Верижният вариант сравнява всяка
    седмица единствено с непосредствено предходната и то само по
    общите им оферти. Фигурата показва и броя съпоставени оферти, за да
    е видимо, че индексът стъпва на тясна и прекъсната обща част, както
    и бележка, че тази обща част се състои от повторни наблюдения на
    една и съща оферта с фиксирана цена.
    """
    chained = transform.chained_basket_index(data.matrix, min_overlap=MIN_OVERLAP)
    continuity = transform.assortment_continuity(data.matrix)

    # Брой съпоставени двойки и колко от тях са с променена цена — за
    # подзаглавието. Изчислението повтаря дефиницията на връзката в
    # chained_basket_index (наличие в две последователни седмици).
    current, previous = data.matrix, data.matrix.shift(1)
    both = current.notna() & previous.notna()
    pairs = int(both.to_numpy().sum())
    changed = int((both & (current != previous)).to_numpy().sum())
    links = int(chained["matched"].gt(0).sum())
    possible = data.n_weeks - 1
    subtitle = (f"От {fmt_number(pairs)} съпоставени оферти редовната цена "
                + ("не е променена при нито една." if changed == 0
                   else "е променена само при една." if changed == 1
                   else f"е променена при {fmt_number(changed)}."))
    note = data.source_note(_join(
        "Горе е индексът на Jevons в рамките на всеки непрекъснат отрязък, като "
        "всеки отрязък започва от 100, а долу е броят оферти, наблюдавани и в "
        f"предходната седмица. Връзка има в {links} от {possible} последователни "
        f"двойки седмици и се изчислява само при поне {MIN_OVERLAP} общи оферти.",
        "Съпоставените двойки са повторни наблюдения на една и съща продуктова "
        "страница. Lidl създава нова страница за всяка оферта и не променя цената "
        "ѝ в срока на офертата, поради което индексът остава 100 по построение, а "
        "не защото цените на пазара са неизменни.",
        _missing_weeks_note(data)))
    path = charts.plot_chained_basket_index(
        chained, label="Индекс в рамките на отрязъка",
        title="Верижен индекс на съпоставените оферти, Lidl",
        subtitle=subtitle, note=note, continuity=continuity,
        filename="lidl_basket_index.png", output_dir=output_dir,
    )
    _save_table(continuity.join(chained), path)
    return path


def fig_lidl_promo_intensity(data: PlatformData, output_dir: Path) -> Path:
    """
    Промоционална интензивност за Lidl. Понеже платформата няма
    балансиран панел, знаменателят е пълната матрица, тоест
    наблюдаваните оферти през съответната седмица. Показателят се чете
    като „колко промоционално е текущото предложение“, а не като дял от
    неизменна кошница.
    """
    intensity = transform.promo_intensity(data.flags, data.matrix)
    share = intensity["share_promo"] * 100
    flagged = list(_advance_offer_weeks(data).index)
    subtitle = (f"Средно {fmt_number(share.mean(), 1, percent=True)} от офертите са "
                f"с промоционална цена, а седмичният дял е между "
                f"{fmt_number(share.min(), 0, percent=True)} и "
                f"{fmt_number(share.max(), 0, percent=True)}.")
    note = data.source_note(_join(
        "Lidl няма постоянен асортимент, затова делът се отнася към "
        "наблюдаваните през седмицата оферти, а не към неизменна кошница.",
        _advance_offer_note(data), _missing_weeks_note(data)))
    path = charts.plot_promo_intensity(
        intensity,
        label="Дял на офертите с промоционална цена",
        title="Промоционална интензивност, Lidl",
        subtitle=subtitle, note=note,
        flagged_weeks=flagged,
        flagged_label="Извличане в края на седмицата*",
        filename="lidl_promo_intensity.png", output_dir=output_dir,
    )
    _save_table(intensity, path)
    return path


# ---------------------------------------------------------------------------
# Стартиране
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s [%(levelname)s] %(message)s")

    args = [a.lower() for a in (sys.argv[1:] if argv is None else argv)]
    valid = {"tmarket", "ebag", "lidl", "all"}
    unknown = sorted(set(args) - valid)
    if unknown:
        print("Непознати аргументи: " + ", ".join(unknown))
        print("Допустими: tmarket (архив), ebag, lidl, all.")
        return 1

    selected = set(args) or {"ebag", "lidl"}
    if "all" in selected:
        selected = {"tmarket", "ebag", "lidl"}

    paths: list[Path | None] = []

    if "tmarket" in selected:
        archive = tmarket_archive_dir()
        log.info("Архив на T-Market: %s", archive)
        tmarket = load_platform("tmarket")
        paths += [
            fig_tmarket_staples(tmarket, archive),
            fig_tmarket_changes(tmarket, archive),
            fig_basket_index(tmarket, archive),
            fig_category_change(tmarket, archive),
            fig_category_trends(tmarket, archive),
            fig_diffusion(tmarket, archive),
            fig_change_direction(tmarket, archive),
            fig_change_distribution(tmarket, archive),
            fig_promo_intensity(tmarket, archive),
            fig_price_distribution(tmarket, archive),
            fig_official_comparison(tmarket, archive, ongoing=False),
        ]

    active = {}
    if "ebag" in selected:
        active["ebag"] = load_platform("ebag")
    if "lidl" in selected:
        active["lidl"] = load_platform("lidl", with_panel=False)

    if active:
        as_of = max(data.last_day for data in active.values())
        out_dir = run_output_dir(as_of)
        log.info("Директория на изпълнението: %s", out_dir)

    if "ebag" in active:
        ebag = active["ebag"]
        paths += [
            fig_basket_index(ebag, out_dir),
            fig_category_change(ebag, out_dir),
            fig_category_trends(ebag, out_dir),
            fig_change_direction(ebag, out_dir),
            fig_change_distribution(ebag, out_dir),
            fig_promo_intensity(ebag, out_dir),
            fig_price_distribution(ebag, out_dir),
            fig_ebag_staples(ebag, out_dir),
            fig_ebag_changes(ebag, out_dir),
            fig_arima(ebag, out_dir),
            fig_official_comparison(ebag, out_dir),
        ]

    if "lidl" in active:
        lidl = active["lidl"]
        paths += [
            fig_lidl_assortment(lidl, out_dir),
            fig_lidl_basket_index(lidl, out_dir),
            fig_lidl_promo_intensity(lidl, out_dir),
        ]
        tables_lidl_statistics(lidl, out_dir)

    print("\nГенерирани фигури (всяка с CSV таблица до нея):")
    for p in paths:
        if p is not None:
            print(f"  {p}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
