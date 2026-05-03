"""
lidl_scraper.py
Скрейпър за https://www.lidl.bg/c/khrani-i-napitki/s10068374

Сайтът е динамичен (зарежда продуктите чрез JS) и може да има
"Зареди още" бутон или безкрайно скролване.

Тристепенна стратегия за извличане:
  Ниво 1: data-gridbox-impression JSON атрибути (структурирани данни)
  Ниво 2: CSS селектори върху DOM (класически подход)
  Ниво 3: Regex heuristic върху суров HTML (последна мрежа)

Ред на pipeline-а:
    scraper  →  cleaner  →  validator  →  loader  →  БД
"""

from playwright.sync_api import sync_playwright
import re
import json
import logging
import time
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

# Rate limiting — минимална пауза между заявки (секунди)
REQUEST_DELAY = 2.0

# Retry конфигурация
MAX_RETRIES = 3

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

    Връща None ако € символ липсва — функцията гарантирано връща EUR
    цена или нищо, никога BGN.
    """
    if not stroke_text:
        return None

    # EUR стойност преди € знак
    eur_match = re.search(r"(\d+[.,]\d{2})\s*€", stroke_text)
    if eur_match:
        return float(eur_match.group(1).replace(",", "."))

    # Без € знак — не може да гарантираме EUR, връщаме None
    return None


def save_html_snapshot(html: str, label: str) -> None:
    """Записва HTML snapshot за по-лесна диагностика при структурни промени."""
    SNAPSHOT_DIR.mkdir(exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    path = SNAPSHOT_DIR / f"{label}_{timestamp}.html"
    path.write_text(html, encoding="utf-8")
    log.warning("HTML snapshot saved: %s", path)


def rate_limit():
    """Пауза между заявки за да не натоварваме сървъра."""
    time.sleep(REQUEST_DELAY)


def safe_goto(page, url: str, retries: int = MAX_RETRIES) -> bool:
    """
    Навигира до URL с retry логика при HTTP грешки (403, 429, 503 и т.н.).
    Връща True при успех, False ако всички опити се провалят.
    """
    for attempt in range(1, retries + 1):
        try:
            response = page.goto(url, wait_until="domcontentloaded", timeout=60000)
            if response and response.status >= 400:
                log.warning(
                    "HTTP %d for %s (attempt %d/%d)",
                    response.status, url, attempt, retries,
                )
                if response.status == 429:
                    wait = REQUEST_DELAY * attempt * 3
                    log.info("Rate limited. Waiting %.0fs…", wait)
                    time.sleep(wait)
                elif response.status in (502, 503, 504):
                    time.sleep(REQUEST_DELAY * attempt * 2)
                else:
                    return False
                continue
            return True
        except Exception as e:
            log.warning("Navigation error for %s (attempt %d/%d): %s",
                        url, attempt, retries, e)
            if attempt < retries:
                time.sleep(REQUEST_DELAY * attempt)
    return False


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


# ===========================================================================
# НИВО 1: Извличане чрез data-gridbox-impression JSON атрибути
#
# Всеки продуктов елемент на Lidl има data-gridbox-impression атрибут,
# който съдържа JSON с id, name, price и др. Тези данни се използват
# за аналитика/tracking и са по-устойчиви от CSS класове при redesign.
# ===========================================================================

def extract_json_products(page) -> list[dict]:
    """
    Извлича product данни от data-gridbox-impression JSON атрибутите
    на всички видими карти. Връща списък от dict-ове.
    """
    try:
        products = page.evaluate("""() => {
            const cards = document.querySelectorAll('[data-gridbox-impression]');
            const results = [];
            for (const card of cards) {
                try {
                    const raw = card.getAttribute('data-gridbox-impression');
                    if (raw) {
                        const data = JSON.parse(decodeURIComponent(raw));
                        // Добавяме URL от линка в картата
                        const link = card.querySelector('a[href*="/p/"]') ||
                                     card.querySelector('a.odsc-tile__link') ||
                                     card.querySelector('a[href]');
                        data._href = link ? link.getAttribute('href') : null;
                        data._fulltitle = card.getAttribute('fulltitle') || null;
                        data._stroke_price_text = (() => {
                            const s = card.querySelector('.ods-price__stroke-price s') ||
                                      card.querySelector('.ods-price__stroke-price');
                            return s ? s.innerText : null;
                        })();
                        results.push(data);
                    }
                } catch(e) {}
            }
            return results;
        }""")
        return products or []
    except Exception as e:
        log.debug("Failed to extract JSON products: %s", e)
        return []


def process_json_product(item: dict, cursor) -> bool:
    """
    Обработва един продукт от data-gridbox-impression JSON през pipeline-а.
    Връща True при успех.
    """
    # Име: предпочитаме fulltitle, после name от JSON
    name = (item.get("_fulltitle") or item.get("name") or "").strip()
    if not name:
        return False

    # URL
    href = item.get("_href") or ""
    if not href:
        return False
    product_url = href if href.startswith("http") else BASE_URL + href
    product_url = product_url.split("#")[0]

    # Цена от JSON (вече в EUR) — това е текущата (евентуално промоционална) цена
    price = item.get("price")
    current_price_eur = float(price) if price is not None else None

    # Зачеркната (стара) цена от DOM елемента
    stroke_text = item.get("_stroke_price_text")
    old_price_eur = parse_eur_from_stroke(stroke_text) if stroke_text else None

    if old_price_eur and current_price_eur and old_price_eur > current_price_eur:
        price_regular = old_price_eur
        price_discount = current_price_eur
    elif current_price_eur:
        price_regular = current_price_eur
        price_discount = None
    else:
        price_regular = None
        price_discount = None

    # --- Sanity check: per-unit price confusion (defense in depth) ---
    # Per-unit цени са обикновено < 10% от основната цена. Ако ratio-то е
    # екстремно малко, най-вероятно сме извлекли per-unit цена — пропускаме.
    if (price_regular and price_regular > 0
            and price_discount is not None
            and price_discount / price_regular < 0.10):
        log.warning(
            "Suspicious price ratio for '%s': regular=%.2f discount=%.2f "
            "(%.1f%%) — likely per-unit price confusion. Skipped.",
            name, price_regular, price_discount,
            100 * price_discount / price_regular,
        )
        return False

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
    price_errors = validate_price_history(price_data)

    if product_errors or price_errors:
        log.warning(
            "Invalid JSON data for '%s' - skipped. Errors: product=%s | price=%s",
            name, product_errors or {}, price_errors or {},
        )
        return False

    save_product_with_price(cursor, product_data, price_data)
    return True


def scrape_via_json(page, cursor, conn) -> int | None:
    """
    НИВО 1: Зарежда всички продукти (scroll + load more), после
    извлича данните от JSON атрибутите.
    Връща броя успешни продукти, или None ако JSON данни не са налични.
    """
    # Скролваме и парсваме инкрементално (за да заобиколим DOM виртуализация)
    seen_ids: set[str] = set()
    success_count = 0

    page.evaluate("window.scrollTo(0, 0)")
    page.wait_for_timeout(1000)

    total_height = page.evaluate("document.body.scrollHeight")
    viewport_height = page.evaluate("window.innerHeight")
    scroll_step = viewport_height // 2
    current_pos = 0

    log.info(
        "[JSON] Scrolling and parsing: height=%d, viewport=%d, step=%d",
        total_height, viewport_height, scroll_step,
    )

    first_pass = True

    # Защита срещу безкраен цикъл при infinite scroll: при ~10000 продукта
    # на страница и scroll_step ~500px, 500 итерации са достатъчни за всякакъв
    # реалистичен Lidl каталог.
    MAX_ITERATIONS = 500
    iterations = 0

    while current_pos < total_height:
        iterations += 1
        if iterations > MAX_ITERATIONS:
            log.warning(
                "[JSON] Reached max iterations (%d) — stopping scroll loop.",
                MAX_ITERATIONS,
            )
            break
        items = extract_json_products(page)

        if first_pass and not items:
            log.warning("[JSON] No data-gridbox-impression attributes found — falling back.")
            return None
        first_pass = False

        new = 0
        for item in items:
            pid = str(item.get("id", ""))
            if pid and pid in seen_ids:
                continue
            if pid:
                seen_ids.add(pid)
            try:
                if process_json_product(item, cursor):
                    new += 1
            except Exception as e:
                log.warning("Error processing JSON product: %s", e)

        if new > 0:
            success_count += new
            conn.commit()
            log.info(
                "  [JSON] Position %d/%d — new: %d, total: %d (commit)",
                current_pos, total_height, new, success_count,
            )

        current_pos += scroll_step
        page.evaluate(f"window.scrollTo(0, {current_pos})")
        page.wait_for_timeout(800)
        total_height = page.evaluate("document.body.scrollHeight")

    # Финално парсване на дъното
    items = extract_json_products(page)
    new = 0
    for item in items:
        pid = str(item.get("id", ""))
        if pid and pid in seen_ids:
            continue
        if pid:
            seen_ids.add(pid)
        try:
            if process_json_product(item, cursor):
                new += 1
        except Exception as e:
            log.warning("Error processing JSON product: %s", e)
    if new > 0:
        conn.commit()
    success_count += new

    # Картите са били намерени, но всички продукти са се провалили на
    # парсване/валидация — връщаме None, за да активираме DOM fallback-а
    # в scrape_lidl (паритет с scroll_and_scrape и tmarket scrape_category_dom).
    if success_count == 0:
        log.warning(
            "[JSON] Found cards but parsed 0 products — falling back to DOM."
        )
        return None

    return success_count


# ===========================================================================
# НИВО 2: DOM-базирано извличане чрез CSS селектори
# ===========================================================================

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
            if parse_product_dom(card, cursor):
                new_success += 1
        except Exception as e:
            log.warning("Error parsing product card: %s", e)

    return new_success


def scroll_and_scrape(page, cursor, conn) -> int | None:
    """
    НИВО 2: Скролва и парсва чрез DOM селектори.
    Връща броя успешни продукти, или None ако нищо не е намерено.
    """
    seen_ids: set[str] = set()
    success_count = 0

    page.evaluate("window.scrollTo(0, 0)")
    page.wait_for_timeout(1000)

    total_height = page.evaluate("document.body.scrollHeight")
    viewport_height = page.evaluate("window.innerHeight")
    scroll_step = viewport_height // 2
    current_pos = 0

    log.info(
        "[DOM] Scrolling and parsing: height=%d, viewport=%d, step=%d",
        total_height, viewport_height, scroll_step,
    )

    while current_pos < total_height:
        new = scrape_visible_cards(page, cursor, seen_ids)
        success_count += new

        if new > 0:
            conn.commit()
            log.info(
                "  [DOM] Position %d/%d — new: %d, total: %d (commit)",
                current_pos, total_height, new, success_count,
            )

        current_pos += scroll_step
        page.evaluate(f"window.scrollTo(0, {current_pos})")
        page.wait_for_timeout(800)
        total_height = page.evaluate("document.body.scrollHeight")

    # Финално парсване на дъното
    new = scrape_visible_cards(page, cursor, seen_ids)
    if new > 0:
        conn.commit()
    success_count += new

    if success_count == 0:
        return None
    return success_count


# ---------------------------------------------------------------------------
# Парсване на продукт от DOM елемент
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


def parse_product_dom(card, cursor) -> bool:
    """
    НИВО 2: Извлича данни от един DOM продуктов елемент.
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

    # 3. JSON fallback за цена
    if current_price_eur is None:
        impression = card.get_attribute("data-gridbox-impression")
        if impression:
            try:
                data = json.loads(unquote(impression))
                eur_price = data.get("price")
                if eur_price is not None:
                    current_price_eur = float(eur_price)
            except Exception:
                pass

    # 4. Определяме regular / discount
    if old_price_eur and current_price_eur:
        price_regular = old_price_eur
        price_discount = current_price_eur
    elif current_price_eur:
        price_regular = current_price_eur
        price_discount = None
    else:
        price_regular = None
        price_discount = None

    # 5. Regex fallback
    if price_regular is None:
        full_text = card.inner_text()
        eur_prices = re.findall(r"(\d+[.,]\d{2})\s*€", full_text)
        if eur_prices:
            price_regular = float(eur_prices[0].replace(",", "."))
        else:
            prices = PRICE_PATTERN.findall(full_text)
            if prices:
                price_regular = float(prices[0].replace(",", "."))
            else:
                log.warning("Price not found for '%s' (%s)", name, product_url)

    # --- Sanity check: per-unit price confusion (defense in depth) ---
    if (price_regular and price_regular > 0
            and price_discount is not None
            and price_discount / price_regular < 0.10):
        log.warning(
            "Suspicious price ratio for '%s': regular=%.2f discount=%.2f "
            "(%.1f%%) — likely per-unit price confusion. Skipped.",
            name, price_regular, price_discount,
            100 * price_discount / price_regular,
        )
        save_html_snapshot(card.inner_html(), "suspicious_price_ratio_lidl")
        return False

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
            "Invalid data for '%s' (%s) — skipped. Errors: product=%s | price=%s",
            name, product_url, product_errors or {}, price_errors or {},
        )
        return False

    save_product_with_price(cursor, product_data, price_data)
    return True


# ===========================================================================
# НИВО 3: Heuristic (regex) извличане от суровия HTML
# ===========================================================================

# Regex за Lidl продуктови линкове
PRODUCT_LINK_PATTERN = re.compile(
    r'<a[^>]+href="(/p/[^"]+)"[^>]*>([^<]+)</a>',
    re.IGNORECASE,
)

NEARBY_PRICE_PATTERN = re.compile(
    r'(\d{1,4}[.,]\d{2})\s*(?:€|EUR)',
    re.IGNORECASE,
)


def scrape_heuristic(page, cursor, conn) -> int:
    """
    НИВО 3: Извлича продукти чрез regex анализ на суровия HTML.
    """
    html = page.content()
    links = PRODUCT_LINK_PATTERN.findall(html)

    if not links:
        log.error("[Heuristic] No product links found in HTML. All levels failed.")
        save_html_snapshot(html, "heuristic_fail_lidl")
        return 0

    log.info("[Heuristic] Found %d product links", len(links))

    success = 0
    seen_urls = set()

    for href, raw_name in links:
        product_url = BASE_URL + href.split("#")[0]
        if product_url in seen_urls:
            continue
        seen_urls.add(product_url)

        name = raw_name.strip()
        if not name or len(name) < 2:
            continue

        # Търсим най-близката EUR цена
        link_pos = html.find(href)
        price_regular = None
        if link_pos >= 0:
            nearby_html = html[link_pos:link_pos + 500]
            price_match = NEARBY_PRICE_PATTERN.search(nearby_html)
            if price_match:
                price_regular = float(price_match.group(1).replace(",", "."))

        product_data = clean_product({
            "name":        name,
            "category":    CATEGORY_NAME,
            "product_url": product_url,
            "source_site": SOURCE_SITE,
        })
        price_data = clean_price({
            "price_regular":  price_regular,
            "price_discount": None,
            "currency":       "EUR",
        })

        product_errors = validate_product(product_data)
        price_errors = validate_price_history(price_data)
        if product_errors or price_errors:
            continue

        save_product_with_price(cursor, product_data, price_data)
        success += 1

    conn.commit()
    log.info("[Heuristic] Successfully processed: %d / %d", success, len(seen_urls))
    return success


# ===========================================================================
# Оркестрация: опитва Ниво 1 → Ниво 2 → Ниво 3
# ===========================================================================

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
                log.info("Opening: %s", CATEGORY_URL)
                rate_limit()

                if not safe_goto(page, CATEGORY_URL):
                    log.error("Cannot load Lidl category page after retries.")
                    return

                page.wait_for_timeout(2000)
                accept_cookies(page)

                # Изчакваме продуктите да се появят
                loaded = False
                for attempt in range(1, MAX_RETRIES + 1):
                    if wait_for_products(page):
                        loaded = True
                        break
                    log.warning(
                        "Attempt %d/%d: no product cards. Reloading…",
                        attempt, MAX_RETRIES,
                    )
                    if attempt < MAX_RETRIES:
                        page.reload(timeout=60000)
                        page.wait_for_timeout(3000)

                if not loaded:
                    log.error("No product cards found after %d attempts.", MAX_RETRIES)
                    save_html_snapshot(page.content(), "no_products_lidl")
                    return

                # Зареждаме всички продукти (load more + scroll)
                log.info("Loading all products...")
                clicks = load_all_products(page)
                log.info("Load more clicks: %d", clicks)

                # --- Ниво 1: JSON атрибути ---
                log.info("Trying Level 1: JSON extraction...")
                result = scrape_via_json(page, cursor, conn)
                if result is not None:
                    log.info("[JSON] Total: %d products", result)
                    return

                # --- Ниво 2: DOM селектори ---
                log.info("Trying Level 2: DOM selectors...")
                result = scroll_and_scrape(page, cursor, conn)
                if result is not None:
                    log.info("[DOM] Total: %d products", result)
                    return

                # --- Ниво 3: Heuristic ---
                log.info("Trying Level 3: Heuristic extraction...")
                result = scrape_heuristic(page, cursor, conn)
                log.info("[Heuristic] Total: %d products", result)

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