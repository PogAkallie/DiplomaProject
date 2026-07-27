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

Специфика на Lidl: ротационният асортимент не оставя балансиран
панел, а в базата платформата има една единствена категория („Храни
и напитки", както е структуриран сайтът), поради което нито панелните
показатели, нито категорийна разбивка са приложими. Затова Lidl се
описва с показатели без изискване за стабилен състав: структура на
ротацията (нови срещу повторени продукти по седмици) и промоционална
интензивност върху наблюдаваните продукти. Ценовата твърдост при
повторна поява (repeat_price_stability) се изчислява и цитира в
текста, без собствена фигура.

Изходна структура (в analysis_results/ в корена на проекта):
  tmarket_archive/   фигурите на T-Market. Данните на платформата са
      замразени след преустановяването на дейността ѝ, затова тези
      фигури се създават еднократно с изрична команда и не участват
      в седмичното изпълнение. В противен случай всяка седмична папка
      би съдържала идентични техни копия.
  result_<дата>/     фигурите на активните платформи от съответното
      изпълнение, например result_2026-07-27. Всяко седмично
      изпълнение оставя своя датирана папка, а по-старите папки се
      запазват като хронологичен архив за сравнение между седмиците.
      Датата е по ISO 8601 в UTC, по същата конвенция като scraped_at,
      поради което папките се подреждат хронологично и при азбучно
      сортиране. Повторно стартиране в същия ден презаписва фигурите
      в същата папка.

Подборът на продуктите е ръчен и предварително мотивиран:
  - fig_tmarket_staples: представителни основни стоки с пълно
    присъствие (10/10 седмици) — демонстрират твърдостта на
    редовните цени при жива промоционална активност;
  - fig_tmarket_changes: продукти с РЕГИСТРИРАНА промяна на
    редовната цена, подбрани от списъка на всичките 106 променили се
    (candidate_products.py и анализът на промените) — демонстрират
    как изглеждат действителните ценови корекции. Изрично са
    изключени записите със смяна на търговската единица (напр.
    цена на стек → цена на брой), документирани отделно в раздела
    за качество на данните.

Стартиране от корена на проекта:
    python analysis/make_figures.py            активните платформи (eBag, Lidl)
    python analysis/make_figures.py tmarket    еднократният архив на T-Market
    python analysis/make_figures.py all        всичко наведнъж
"""

import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from analysis import charts, data_access, transform


log = logging.getLogger(__name__)

# Корен на архива с резултати — производен път по същата логика като
# DB_NAME в database.py и FIGURES_DIR в charts.py.
RESULTS_DIR = Path(__file__).resolve().parent.parent / "analysis_results"


def run_output_dir(base_dir: Path = RESULTS_DIR) -> Path:
    """
    Създава и връща директорията за текущото седмично изпълнение:
    analysis_results/result_<дата в UTC>. Тук се записват фигурите на
    активните платформи, чиито данни растат всяка седмица.
    """
    today = datetime.now(timezone.utc).date().isoformat()
    out_dir = base_dir / f"result_{today}"
    out_dir.mkdir(parents=True, exist_ok=True)
    return out_dir


def tmarket_archive_dir(base_dir: Path = RESULTS_DIR) -> Path:
    """
    Създава и връща постоянната директория analysis_results/tmarket_archive.

    Данните на T-Market са замразени, тъй като платформата преустанови
    дейност, поради което фигурите ѝ не се променят между изпълненията.
    Еднократното им създаване тук, вместо във всяка датирана папка,
    избягва натрупването на идентични копия.
    """
    out_dir = base_dir / "tmarket_archive"
    out_dir.mkdir(parents=True, exist_ok=True)
    return out_dir


def _tmarket_weekly():
    """Общи структури за фигурите на T-Market (зареждат се веднъж)."""
    obs = data_access.load_price_observations(sources=["tmarket"])
    weekly = transform.weekly_regular_prices(obs)
    flags = transform.weekly_promo_flags(obs)
    return weekly, flags


def _panel_for(source: str):
    """
    Балансиран панел за една платформа: наблюдения → седмична решетка
    → матрица → панел. Обща основа за индекса и за дифузията.
    """
    obs = data_access.load_price_observations(sources=[source])
    weekly = transform.weekly_regular_prices(obs)
    matrix = transform.weekly_price_matrix(weekly)
    panel, _ = transform.balanced_panel(matrix)
    return panel


def _basket_index_for(source: str):
    """Кошничен индекс за една платформа + размер на панела за легендата."""
    panel = _panel_for(source)
    return transform.basket_index(panel), panel.shape[1]


def fig_tmarket_staples(weekly, flags, output_dir: Path | None = None) -> Path:
    """
    Основни стоки с пълно присъствие: редовната цена е неподвижна
    през целия период, а промоционалните седмици (маркерите) са
    чести — ценовата активност тече през промоционалния канал.
    """
    products = {
        316: "Прясно мляко ВЕРЕЯ 3% 2 л",
        518: "Яйца BALTICOVO M 10 бр.",
        707: "Ориз FIORRE Класик 1 кг",
        192: "Хляб EXTRA LINE Добруджа 650 г",
        677: "Брашно СОФИЯ МЕЛ екстра 1 кг",
        1022: "Слънчогледово олио Клас 1 л",
    }
    return charts.plot_price_trajectories(
        weekly,
        product_ids=list(products),
        labels=products,
        promo_flags=flags,
        title="Редовни цени на основни стоки, T-Market, април – юни 2026 г.",
        filename="tmarket_staples.png",
        output_dir=output_dir,
    )


def fig_tmarket_changes(weekly, flags, output_dir: Path | None = None) -> Path:
    """
    Продукти с регистрирана промяна на редовната цена: как изглеждат
    действителните корекции — стъпаловидни, редки и в двете посоки.
    Подбор: разпознаваеми стоки от групите с най-много промени
    (колбаси, захарни изделия, напитки, хлебни изделия), плюс една
    неподвижна основна стока (хляб) като отправна линия.
    """
    products = {
        206: "Хляб СИМИД Добруджа 500 г (без промяна)",
        174: "Фини точени кори БЕЛЛА 400 г",
        2151: "Наденица ЛЕКИ Лионска 400 г",
        2335: "Минерална вода Михалково 1,5 л",
        1776: "Шоколад MILKA млечен 90 г",
        1303: "Вафла МОРЕНИ Maxx 49 г",
    }
    return charts.plot_price_trajectories(
        weekly,
        product_ids=list(products),
        labels=products,
        promo_flags=flags,
        title="Продукти с промяна на редовната цена, T-Market, април – юни 2026 г.",
        filename="tmarket_changes.png",
        output_dir=output_dir,
    )


def fig_tmarket_basket_index(output_dir: Path | None = None) -> Path:
    """
    Кошничен индекс на Jevons само за T-Market върху балансирания му
    панел (праг 80% присъствие). Периодът е затворен, април – юни
    2026 г., тъй като платформата преустанови дейност.
    """
    idx, n_products = _basket_index_for("tmarket")
    return charts.plot_basket_index(
        {f"T-Market ({n_products} продукта)": idx},
        title="Кошничен ценови индекс, T-Market (Jevons, база 100)",
        filename="tmarket_basket_index.png",
        output_dir=output_dir,
    )


def fig_ebag_basket_index(output_dir: Path | None = None) -> Path:
    """
    Кошничен индекс на Jevons само за eBag върху балансирания му
    панел (праг 80% присъствие). Редът расте с всяко седмично
    изпълнение, затова фигурата се създава наново всяка седмица в
    датираната папка на изпълнението.
    """
    idx, n_products = _basket_index_for("ebag")
    return charts.plot_basket_index(
        {f"eBag ({n_products} продукта)": idx},
        title="Кошничен ценови индекс, eBag (Jevons, база 100)",
        filename="ebag_basket_index.png",
        output_dir=output_dir,
    )


def fig_tmarket_diffusion(output_dir: Path | None = None) -> Path:
    """
    Дифузия на промените само за T-Market: какъв дял от панела
    поскъпва и какъв поевтинява всяка седмица. Периодът е затворен,
    април – юни 2026 г. Фигурата допълва индекса, който измерва
    размера на движението, с неговата широчина.
    """
    panel = _panel_for("tmarket")
    diff = transform.price_change_diffusion(panel)
    return charts.plot_diffusion(
        diff,
        title=f"Дифузия на ценовите промени, T-Market "
              f"(панел {panel.shape[1]} продукта)",
        filename="tmarket_diffusion.png",
        output_dir=output_dir,
    )


def fig_ebag_diffusion(output_dir: Path | None = None) -> Path:
    """
    Дифузия на промените само за eBag. Редът расте с всяко седмично
    изпълнение и фигурата се създава наново в датираната папка.
    """
    panel = _panel_for("ebag")
    diff = transform.price_change_diffusion(panel)
    return charts.plot_diffusion(
        diff,
        title=f"Дифузия на ценовите промени, eBag "
              f"(панел {panel.shape[1]} продукта)",
        filename="ebag_diffusion.png",
        output_dir=output_dir,
    )


def fig_tmarket_promo_intensity(output_dir: Path | None = None) -> Path:
    """
    Промоционална интензивност само за T-Market: делът на продуктите
    от панела с промоционална цена по седмици. Документира канала,
    през който тече ценовата активност при неподвижни редовни цени.
    """
    obs = data_access.load_price_observations(sources=["tmarket"])
    panel = _panel_for("tmarket")
    flags = transform.weekly_promo_flags(obs)
    intensity = transform.promo_intensity(flags, panel)
    return charts.plot_promo_intensity(
        intensity,
        label=f"T-Market (панел {panel.shape[1]} продукта)",
        title="Промоционална интензивност, T-Market, април – юни 2026 г.",
        filename="tmarket_promo_intensity.png",
        output_dir=output_dir,
    )


def fig_ebag_promo_intensity(output_dir: Path | None = None) -> Path:
    """
    Промоционална интензивност само за eBag. Редът расте с всяко
    седмично изпълнение и фигурата се създава наново в датираната
    папка на изпълнението.
    """
    obs = data_access.load_price_observations(sources=["ebag"])
    panel = _panel_for("ebag")
    flags = transform.weekly_promo_flags(obs)
    intensity = transform.promo_intensity(flags, panel)
    return charts.plot_promo_intensity(
        intensity,
        label=f"eBag (панел {panel.shape[1]} продукта)",
        title="Промоционална интензивност, eBag",
        filename="ebag_promo_intensity.png",
        output_dir=output_dir,
    )


def fig_lidl_assortment(output_dir: Path | None = None) -> Path:
    """
    Структура на ротационния асортимент на Lidl: наблюдавани продукти
    по седмици, разделени на нови за периода и повторени. Фигурата е
    визуалната обосновка защо панелните показатели не са приложими
    за платформата.
    """
    obs = data_access.load_price_observations(sources=["lidl"])
    weekly = transform.weekly_regular_prices(obs)
    assortment = transform.weekly_assortment(weekly)
    return charts.plot_weekly_assortment(
        assortment,
        title="Структура на наблюдавания асортимент, Lidl",
        filename="lidl_assortment.png",
        output_dir=output_dir,
    )


def fig_lidl_promo_intensity(output_dir: Path | None = None) -> Path:
    """
    Промоционална интензивност само за Lidl. Понеже платформата няма
    балансиран панел, знаменателят е пълната матрица, тоест
    наблюдаваните продукти през съответната седмица. Показателят се
    чете като "колко промоционално е текущото предложение", а не като
    дял от неизменна кошница, и това уточнение придружава фигурата в
    текста.
    """
    obs = data_access.load_price_observations(sources=["lidl"])
    weekly = transform.weekly_regular_prices(obs)
    matrix = transform.weekly_price_matrix(weekly)
    flags = transform.weekly_promo_flags(obs)
    intensity = transform.promo_intensity(flags, matrix)
    return charts.plot_promo_intensity(
        intensity,
        label="Lidl (наблюдавани продукти, ротационен асортимент)",
        title="Промоционална интензивност, Lidl",
        filename="lidl_promo_intensity.png",
        output_dir=output_dir,
    )


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s [%(levelname)s] %(message)s")

    args = [a.lower() for a in (sys.argv[1:] if argv is None else argv)]
    valid = {"tmarket", "ebag", "lidl", "all"}
    unknown = sorted(set(args) - valid)
    if unknown:
        print("Непознати аргументи: " + ", ".join(unknown))
        print("Допустими: tmarket (еднократен архив), ebag, lidl, all.")
        return 1

    selected = set(args) or {"ebag", "lidl"}
    if "all" in selected:
        selected = {"tmarket", "ebag", "lidl"}

    paths: list[Path] = []

    if "tmarket" in selected:
        archive = tmarket_archive_dir()
        log.info("Архив на T-Market: %s", archive)
        weekly, flags = _tmarket_weekly()
        paths += [
            fig_tmarket_staples(weekly, flags, archive),
            fig_tmarket_changes(weekly, flags, archive),
            fig_tmarket_basket_index(archive),
            fig_tmarket_diffusion(archive),
            fig_tmarket_promo_intensity(archive),
        ]

    if "ebag" in selected or "lidl" in selected:
        out_dir = run_output_dir()
        log.info("Директория на изпълнението: %s", out_dir)

    if "ebag" in selected:
        paths += [
            fig_ebag_basket_index(out_dir),
            fig_ebag_diffusion(out_dir),
            fig_ebag_promo_intensity(out_dir),
        ]

    if "lidl" in selected:
        paths += [
            fig_lidl_assortment(out_dir),
            fig_lidl_promo_intensity(out_dir),
        ]

    print("\nГенерирани фигури:")
    for p in paths:
        print(f"  {p}")
    return 0


if __name__ == "__main__":
    sys.exit(main())