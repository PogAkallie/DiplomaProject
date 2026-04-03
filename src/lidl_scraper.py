"""
lidl_scraper.py
Скрейпър за https://www.lidl.bg/c/khrani-i-napitki/s10068374

Сайтът е динамичен (зарежда продуктите чрез JS) и може да има
"Зареди още" бутон или безкрайно скролване.

Ред на pipeline-а:
    scraper  →  cleaner  →  validator  →  loader  →  БД
"""

from playwright.sync_api import sync_playwright
import re
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote

from pipeline.cleaner import clean_product, clean_price
from pipeline.validator import validate_product, validate_price_history
from pipeline.loader import save_product_with_price
from database.database import get_connection, create_tables

# ---------------------------------------------------------------------------
# Конфигурация
# ---------------------------------------------------------------------------

BASE_URL = "https://www.lidl.bg"
CATEGORY_URL = "https://www.lidl.bg/c/khrani-i-napitki/s10068374"
SOURCE_SITE = "lidl"
CATEGORY_NAME = "Храни и напитки"

# Директория за HTML snapshot-и при непознати структури
SNAPSHOT_DIR = Path("html_snapshots")

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Конфигурация на селекторите — единственото място, което се редактира
# при промяна на HTML структурата на сайта.
#
# Всяко поле е списък от селектори. Пробват се по ред — използва се
# първият, който върне резултат.
# ---------------------------------------------------------------------------

SELECTORS = {
    # Контейнер за един продукт
    # Реалната структура: <div class="odsc-tile ... product-grid-box" ...>
    "product_card": [
        "div.product-grid-box",
        ".product-grid-box",
        "[data-gridbox-impression]",
        "div.odsc-tile[fulltitle]",
    ],

    # Линк с името на продукта
    # Реалната структура: <a class="odsc-tile__link" href="...">Име</a>
    "product_name_link": [
        "a.odsc-tile__link",
        "a[class*='odsc-tile__link']",
        ".product-grid-box__title a",
        "a[href*='/p/']",
    ],

    # Само текст на името (без линк) — fallback
    "product_name_text": [
        ".product-grid-box__title",
        "[class*='product-grid-box__title']",
    ],

    # Зачеркната (стара) цена — елемент <s> вътре в .ods-price__stroke-price
    # Съдържа текст като: "4.34 € (8.49 ЛВ.)"
    "old_price": [
        ".ods-price__stroke-price s",
        ".ods-price__stroke-price",
        "s[data-v-87bc7ea2]",
    ],

    # Актуална цена — .ods-price__value
    # ВНИМАНИЕ: Има два елемента — първият е в EUR (3.79€*),
    # вторият е в BGN (7.41ЛВ.*). Ценовата логика ги различава.
    "current_price": [
        ".ods-price__value",
    ],

    # Бутон за приемане на бисквитките
    "cookie_accept": [
        "button#onetrust-accept-btn-handler",
        "#onetrust-accept-btn-handler",
        "button[id*='accept']",
        "button.js-accept-cookies",
        "button[data-testid='cookie-accept']",
        ".cookie-overlay__btn--accept",
        "button[class*='accept'][class*='cookie']",
        "#CybotCookiebotDialogBodyButtonAccept",
    ],

    # Бутон "Зареди още" / "Покажи повече"
    # Реалната структура: <button class="s-load-more__button ...">
    "load_more": [
        "button.s-load-more__button",
        "button[class*='s-load-more']",
        "button[class*='load-more']",
        "button[class*='loadMore']",
        "[data-testid='load-more-button']",
    ],
}

# Regex за числа от вида: 1,99 / 1.99 / 12.50 лв / 2,49€
PRICE_PATTERN = re.compile(r"(\d+[.,]\d{2})")


# ---------------------------------------------------------------------------
# Помощни функции
# ---------------------------------------------------------------------------

def query_first(element, selector_list):
    """Пробва селекторите по ред и връща първия намерен елемент или None."""
    for selector in selector_list:
        try:
            el = element.query_selector(selector)
            if el:
                return el
        except Exception:
            continue
    return None


def parse_price(price_text: str | None) -> float | None:
    """
    Извлича цена от текст. Поддържа:
      - "1,99" / "1.99"
      - "7.41ЛВ.*" / "3.79€*"
      - "4.34 € (8.49 ЛВ.)" — зачеркната цена с EUR и BGN
      - всякакви допълнителни символи около числото
    Regex като последна мрежа — устойчив на промени в суфикси/префикси.
    """
    if not price_text:
        return None

    cleaned = (
        price_text
        .replace("ЛВ.", "")
        .replace("лв.", "")
        .replace("лв", "")
        .replace("лева", "")
        .replace("€", "")
        .replace("BGN", "")
        .replace("EUR", "")
        .replace("*", "")
        .replace("\xa0", " ")   # non-breaking space
        .strip()
    )

    # Lidl понякога показва "1 99" (цяла и стотинки разделени с интервал)
    # Нормализираме: "1 99" → "1.99"
    spaced = re.match(r"^(\d+)\s+(\d{2})$", cleaned)
    if spaced:
        cleaned = f"{spaced.group(1)}.{spaced.group(2)}"

    cleaned = cleaned.replace(",", ".").strip()
    try:
        return float(cleaned)
    except ValueError:
        pass

    # Fallback — regex върху оригиналния текст
    match = PRICE_PATTERN.search(price_text)
    if match:
        value = match.group(1).replace(",", ".")
        try:
            return float(value)
        except ValueError:
            pass

    log.warning("Unable to parse price from: %r", price_text)
    return None


def parse_eur_from_stroke(stroke_text: str) -> float | None:
    """
    Извлича EUR цената от зачеркнат текст като "4.34 € (8.49 ЛВ.)".
    Взима числото непосредствено преди '€'.
    """
    if not stroke_text:
        return None

    # Опит 1: EUR стойност преди € знак
    eur_match = re.search(r"(\d+[.,]\d{2})\s*€", stroke_text)
    if eur_match:
        return float(eur_match.group(1).replace(",", "."))

    # Опит 2: fallback — взима първото число (без валута)
    return parse_price(stroke_text)


def save_html_snapshot(html: str, label: str) -> None:
    """Записва HTML snapshot за по-лесна диагностика при структурни промени."""
    SNAPSHOT_DIR.mkdir(exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    path = SNAPSHOT_DIR / f"{label}_{timestamp}.html"
    path.write_text(html, encoding="utf-8")
    log.warning("HTML snapshot saved: %s", path)


# ---------------------------------------------------------------------------
# Взаимодействие с браузъра
# ---------------------------------------------------------------------------

def accept_cookies(page) -> None:
    """Опитва да приеме cookie банера ако се появи."""
    for selector in SELECTORS["cookie_accept"]:
        try:
            page.wait_for_selector(selector, timeout=5000)
            page.click(selector)
            page.wait_for_timeout(1500)
            log.info("Cookies accepted through: %s", selector)
            return
        except Exception:
            continue
    log.info("Cookie banner not found or already accepted.")


def wait_for_products(page) -> bool:
    """Изчаква продуктовите карти. Връща False ако нищо не се зареди."""
    for selector in SELECTORS["product_card"]:
        try:
            page.wait_for_selector(selector, timeout=20000)
            return True
        except Exception:
            continue
    return False


def load_all_products(page) -> int:
    """
    Зарежда всички продукти чрез клик на "Зареди още".
    Връща броя кликове (не броя продукти — те се парсват отделно).
    """
    attempts = 0
    max_attempts = 50  # предпазен ограничител

    while attempts < max_attempts:
        attempts += 1

        load_more_btn = query_first(page, SELECTORS["load_more"])
        if load_more_btn:
            try:
                is_visible = load_more_btn.is_visible()
                is_enabled = load_more_btn.is_enabled()
            except Exception:
                is_visible, is_enabled = False, False

            if is_visible and is_enabled:
                try:
                    load_more_btn.scroll_into_view_if_needed()
                    page.wait_for_timeout(500)
                    load_more_btn.click()
                    page.wait_for_timeout(2500)
                    log.info("  'Load more' — click %d", attempts)
                    continue
                except Exception as e:
                    log.warning("  Error clicking 'Load more': %s", e)

        # Ако няма бутон — скролваме до дъното
        prev_height = page.evaluate("document.body.scrollHeight")
        page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        page.wait_for_timeout(2000)
        new_height = page.evaluate("document.body.scrollHeight")

        if new_height == prev_height:
            log.info("  All products loaded (scroll reached the bottom).")
            break

    return attempts


def _get_product_id(card) -> str | None:
    """Извлича уникален product ID от data-gridbox-impression или URL."""
    impression = card.get_attribute("data-gridbox-impression")
    if impression:
        try:
            data = json.loads(unquote(impression))
            pid = data.get("id")
            if pid:
                return str(pid)
        except Exception:
            pass

    # Fallback: product ID от data-qa-label
    qa = card.get_attribute("data-qa-label")
    if qa:
        return qa

    # Fallback: href
    link = card.query_selector("a.odsc-tile__link")
    if link:
        return link.get_attribute("href")

    return None


def scrape_visible_cards(page, cursor, seen_ids: set) -> int:
    """
    Парсва всички видими продуктови карти на екрана.
    Пропуска вече обработени (по seen_ids).
    Връща броя нови успешно парснати продукти.
    """
    cards = []
    for selector in SELECTORS["product_card"]:
        cards = page.query_selector_all(selector)
        if cards:
            break

    new_success = 0
    for card in cards:
        product_id = _get_product_id(card)
        if product_id and product_id in seen_ids:
            continue
        if product_id:
            seen_ids.add(product_id)

        try:
            if parse_product(card, cursor):
                new_success += 1
        except Exception as e:
            log.warning("Error parsing product card: %s", e)

    return new_success


def scroll_and_scrape(page, cursor, conn) -> int:
    """
    След като всички продукти са заредени (чрез load_all_products),
    скролва бавно от горе до долу и парсва видимите карти на всяка
    позиция. Това заобикаля виртуализацията на DOM-а.
    """
    seen_ids: set[str] = set()
    success_count = 0

    # Скролваме до най-горе
    page.evaluate("window.scrollTo(0, 0)")
    page.wait_for_timeout(1000)

    total_height = page.evaluate("document.body.scrollHeight")
    viewport_height = page.evaluate("window.innerHeight")
    scroll_step = viewport_height // 2  # припокриване за сигурност
    current_pos = 0

    log.info(
        "Scrolling and parsing: height=%d, viewport=%d, step=%d",
        total_height, viewport_height, scroll_step,
    )

    while current_pos < total_height:
        # Парсваме видимите карти
        new = scrape_visible_cards(page, cursor, seen_ids)
        success_count += new

        if new > 0:
            conn.commit()
            log.info(
                "  Position %d/%d — new: %d, total: %d (commit)",
                current_pos, total_height, new, success_count,
            )

        # Скролваме надолу
        current_pos += scroll_step
        page.evaluate(f"window.scrollTo(0, {current_pos})")
        page.wait_for_timeout(800)

        # Обновяваме височината (може да се е сменила)
        total_height = page.evaluate("document.body.scrollHeight")

    # Финално парсване на дъното
    new = scrape_visible_cards(page, cursor, seen_ids)
    if new > 0:
        conn.commit()
    success_count += new

    return success_count


# ---------------------------------------------------------------------------
# Парсване на продукт
# ---------------------------------------------------------------------------

def get_product_url(card, base_url: str) -> str | None:
    # 1. Линк в name елемент
    name_link = query_first(card, SELECTORS["product_name_link"])
    if name_link:
        href = name_link.get_attribute("href")
        if href:
            full = href if href.startswith("http") else base_url + href
            return full.split("#")[0]

    # 2. href директно на card елемента
    href = card.get_attribute("href")
    if href:
        full = href if href.startswith("http") else base_url + href
        return full.split("#")[0]

    # 3. Всеки <a> вътре в картата
    any_link = card.query_selector("a[href]")
    if any_link:
        href = any_link.get_attribute("href")
        if href:
            full = href if href.startswith("http") else base_url + href
            return full.split("#")[0]

    return None


def get_product_name(card) -> str | None:
    """Извлича името на продукта от картата."""
    # 0. fulltitle атрибут — най-надежден за Lidl
    fulltitle = card.get_attribute("fulltitle")
    if fulltitle and fulltitle.strip():
        return fulltitle.strip()

    # 1. Линк с името
    name_link = query_first(card, SELECTORS["product_name_link"])
    if name_link:
        text = name_link.inner_text().strip()
        if text:
            return text

    # 2. Текстов елемент без линк
    name_el = query_first(card, SELECTORS["product_name_text"])
    if name_el:
        text = name_el.inner_text().strip()
        if text:
            return text

    # 3. data-gridbox-impression JSON (съдържа "name" поле)
    impression = card.get_attribute("data-gridbox-impression")
    if impression:
        try:
            data = json.loads(unquote(impression))
            name = data.get("name", "").strip()
            if name:
                return name
        except Exception:
            pass

    # 4. data-name атрибут
    for attr in ("data-name", "data-product-name", "aria-label"):
        val = card.get_attribute(attr)
        if val and val.strip():
            return val.strip()

    return None


def parse_product(card, cursor) -> bool:
    """
    Извлича данни от един продуктов елемент.
    Връща True при успех, False при неуспех.
    """
    name = get_product_name(card)
    if not name:
        html = card.inner_html()
        save_html_snapshot(html, "unknown_product_card_lidl")
        log.warning("Product name not found. Snapshot saved.")
        return False

    product_url = get_product_url(card, BASE_URL)
    if not product_url:
        log.warning("Product '%s' has no URL — skipped.", name)
        return False

    # --- Ценова логика ---
    # Lidl структура (март 2026):
    #   .ods-price__stroke-price s → "4.34 € (8.49 ЛВ.)" — стара цена
    #   .ods-price__value (може да има 2+):
    #       - първият е в EUR: "3.79€*"
    #       - вторият е в BGN: "7.41ЛВ.*"
    # Ние искаме цените в EUR.

    # 1. Стара (зачеркната) цена в EUR
    old_price_el = query_first(card, SELECTORS["old_price"])
    old_price_eur = None
    if old_price_el:
        old_price_eur = parse_eur_from_stroke(old_price_el.inner_text())

    # 2. Текуща цена — първият .ods-price__value без "ЛВ" е в EUR
    current_price_eur = None
    price_values = card.query_selector_all(".ods-price__value")
    for pv in price_values:
        text = pv.inner_text().strip()
        if "ЛВ" not in text.upper():
            val = parse_price(text)
            if val is not None:
                current_price_eur = val
                break

    # 3. Ако няма EUR елемент, опитваме data-gridbox-impression JSON (вече в EUR)
    if current_price_eur is None:
        impression = card.get_attribute("data-gridbox-impression")
        if impression:
            try:
                data = json.loads(unquote(impression))
                eur_price = data.get("price")
                if eur_price is not None:
                    current_price_eur = float(eur_price)
                    log.info(
                        "Price for '%s' taken from JSON: %.2f EUR",
                        name, current_price_eur,
                    )
            except Exception:
                pass

    # 4. Определяме regular / discount
    if old_price_eur and current_price_eur:
        # Има намаление
        price_regular = old_price_eur
        price_discount = current_price_eur
    elif current_price_eur:
        price_regular = current_price_eur
        price_discount = None
    else:
        price_regular = None
        price_discount = None

    # 5. Последен fallback — regex върху целия текст на картата
    if price_regular is None:
        full_text = card.inner_text()
        # Търсим числа с "€" наблизо
        eur_prices = re.findall(r"(\d+[.,]\d{2})\s*€", full_text)
        if eur_prices:
            price_regular = float(eur_prices[0].replace(",", "."))
            log.info(
                "Price for '%s' found via regex fallback: %.2f EUR",
                name, price_regular,
            )
        else:
            prices = PRICE_PATTERN.findall(full_text)
            if prices:
                price_regular = float(prices[0].replace(",", "."))
            else:
                log.warning("Price not found for '%s' (%s)", name, product_url)

    # --- Pipeline: clean → validate → load ---
    product_data = clean_product({
        "name":        name,
        "category":    CATEGORY_NAME,
        "product_url": product_url,
        "source_site": SOURCE_SITE,
    })
    price_data = clean_price({
        "price_regular":  price_regular,
        "price_discount": price_discount,
        "currency":       "EUR",
    })

    product_errors = validate_product(product_data)
    price_errors   = validate_price_history(price_data)

    if product_errors or price_errors:
        log.warning(
            "Invalid data for '%s' (%s) — skipped. "
            "Errors: product=%s | price=%s",
            name, product_url,
            product_errors or {},
            price_errors or {},
        )
        return False

    save_product_with_price(cursor, product_data, price_data)
    return True


# ---------------------------------------------------------------------------
# Главна scraping функция
# ---------------------------------------------------------------------------

def scrape_lidl():
    create_tables()
    conn = get_connection()
    cursor = conn.cursor()

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(
                headless=True,
                args=[
                    "--disable-blink-features=AutomationControlled",
                    "--no-sandbox",
                    "--disable-setuid-sandbox",
                ],
            )
            context = browser.new_context(
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/146.0.0.0 Safari/537.36 Edg/146.0.0.0"
                ),
                viewport={"width": 1920, "height": 1080},
                java_script_enabled=True,
                locale="bg-BG",
                extra_http_headers={
                    "Accept-Language": "bg-BG,bg;q=0.9,en-US;q=0.8,en;q=0.7",
                    "Accept": (
                        "text/html,application/xhtml+xml,application/xml;"
                        "q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8"
                    ),
                    "sec-ch-ua": (
                        '"Chromium";v="146", "Not-A.Brand";v="24", '
                        '"Microsoft Edge";v="146"'
                    ),
                    "sec-ch-ua-mobile": "?0",
                    "sec-ch-ua-platform": '"Windows"',
                    "Referer": "https://www.lidl.bg/",
                },
            )

            # Скрива webdriver флага
            context.add_init_script(
                "Object.defineProperty(navigator, 'webdriver', { get: () => undefined });"
            )

            page = context.new_page()

            try:
                log.info("Отваряме: %s", CATEGORY_URL)
                page.goto(CATEGORY_URL, wait_until="domcontentloaded", timeout=60000)
                page.wait_for_timeout(2000)

                # Cookie банер
                accept_cookies(page)

                # Изчакваме продуктите да се появят
                if not wait_for_products(page):
                    log.error(
                        "No product cards found. "
                        "The HTML structure has probably changed."
                    )
                    save_html_snapshot(page.content(), "no_products_lidl")
                    return

                # Зареждаме всички продукти (load more)
                log.info("Loading all products...")
                clicks = load_all_products(page)
                log.info("Load more clicks: %d", clicks)

                # Скролваме и парсваме инкрементално
                log.info("Scrolling and parsing products...")
                success_count = scroll_and_scrape(page, cursor, conn)

                log.info(
                    "Done. Successfully processed: %d",
                    success_count,
                )

            except Exception as e:
                log.exception("Fatal error: %s", e)
                conn.rollback()
            finally:
                page.close()
                browser.close()
    finally:
        conn.close()

    log.info("Lidl scraping completed.")


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=[
            logging.FileHandler("scraper.log", encoding="utf-8"),
            logging.StreamHandler(),
        ],
    )
    scrape_lidl()