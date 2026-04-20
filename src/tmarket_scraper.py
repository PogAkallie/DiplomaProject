from playwright.sync_api import sync_playwright
import re
import json
import logging
import time
from datetime import datetime, timezone
from urllib.parse import urljoin
from pathlib import Path

from pipeline.cleaner import clean_product, clean_price
from pipeline.validator import validate_product, validate_price_history
from pipeline.loader import save_product_with_price
from database.database import get_connection, create_tables

# -------------------
# Конфигурация
# -------------------

BASE_URL = "https://tmarketonline.bg"
SOURCE_SITE = "tmarket"

# Директория за HTML snapshot-и при непознати структури
SNAPSHOT_DIR = Path("html_snapshots")

# Rate limiting — минимална пауза между заявки (секунди)
REQUEST_DELAY = 2.0

# Retry конфигурация
MAX_PAGE_RETRIES = 3

log = logging.getLogger(__name__)

CATEGORIES = {
    "Плодове, зеленчуци и ядки": "plodove-zelenchuci-i-yadki",
    "Хляб и хлебни изделия": "hlebni-i-testeni-izdeliya",
    "Млечни продукти и яйца": "mlechni-produkti-i-yayca",
    "Основни и Пакетирани храни": "paketirani-hrani",
    "Месо и риба": "meso",
    "Кафе, чай и захарни изделия": "kafe-chay-i-zaharni-izdeliya",
    "Колбаси и шунки": "kolbasi-i-shunki",
    "Напитки": "napitki",
}

# ---------------------------------------------------------------------------
# Конфигурация на селекторите — единственото място, което се редактира
# при промяна на HTML структурата на сайта.
#
# Всяко поле е списък от селектори. Пробват се по ред — използва се
# първият, който върне резултат.
# ---------------------------------------------------------------------------

SELECTORS = {
    # Контейнер за един продукт
    "product_card": [
        "div._product",
        "div.product-card",
        "article.product",
        "[data-product]",
    ],

    # Линк с името на продукта
    "product_name_link": [
        "h3._product-name-tag a",
        "h2._product-name-tag a",
        ".product-name a",
        ".product-title a",
        "a[href*='/product/']",
    ],

    # Стара (зачеркната) цена при намаление (EUR от bgn2eur)
    "old_price": [
        "del._product-price-old span.bgn2eur-primary-currency",
        "del.price-old span.bgn2eur-primary-currency",
    ],

    # Намалена цена (EUR от bgn2eur)
    "discount_price": [
        "span._product-price-compare span.bgn2eur-primary-currency",
        ".price-discount span.bgn2eur-primary-currency",
    ],

    # Обикновена (пълна) цена без намаление (EUR от bgn2eur)
    "regular_price": [
        "span.bgn2eur-primary-currency",
    ],

    # Бутон "приемам бисквитките"
    "cookie_accept": [
        "button.js-cookies-accept",
        "button#accept-cookies",
        "button[data-accept-cookies]",
        ".cookie-accept",
    ],

    # Loader контейнер (изчаква се да изчезне)
    "loader": [
        "div.js-loading-products.loader-container",
        "div.loading-overlay",
        ".loader",
    ],

    # Бутон "следваща страница"
    # Само селектори с :not(.disabled) - широки selector-и без тази guard
    # мачват елементи дори на последна страница и причиняват безкраен цикъл!
    "next_page": [
        "li.next:not(.disabled) a",
        "li.page-item.next:not(.disabled) a",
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
      - "1,99 лв" / "1.99€"
      - всякакви допълнителни символи около числото
    Regex като последна мрежа - устойчив на промени в суфикси/префикси.
    """
    if not price_text:
        return None

    # Първо — стандартно почистване
    cleaned = price_text.replace("€", "").replace("лв", "").replace(",", ".").strip()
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


def safe_goto(page, url: str, retries: int = MAX_PAGE_RETRIES) -> bool:
    """
    Навигира до URL с retry логика при HTTP грешки (403, 429, 503 и т.н.).
    Връща True при успех, False ако всички опити се провалят.
    """
    for attempt in range(1, retries + 1):
        try:
            response = page.goto(url, timeout=60000)
            if response and response.status >= 400:
                log.warning(
                    "HTTP %d for %s (attempt %d/%d)",
                    response.status, url, attempt, retries,
                )
                if response.status == 429:
                    # Rate limited — изчакваме по-дълго
                    wait = REQUEST_DELAY * attempt * 3
                    log.info("Rate limited. Waiting %.0fs…", wait)
                    time.sleep(wait)
                elif response.status in (502, 503, 504):
                    time.sleep(REQUEST_DELAY * attempt * 2)
                else:
                    # 403, 404 и т.н. — няма смисъл да retry-ваме
                    return False
                continue
            return True
        except Exception as e:
            log.warning("Navigation error for %s (attempt %d/%d): %s",
                        url, attempt, retries, e)
            if attempt < retries:
                time.sleep(REQUEST_DELAY * attempt)
    return False


# ===========================================================================
# НИВО 1: Извличане на данни от вградения cc_page_data JS обект
#
# T-Market вгражда всички продукти на страницата в глобална JS променлива
# cc_page_data.products[]. Тя съдържа name, price, discount_price, currency,
# url, category, brand и др. Тези данни са за вътрешна аналитика и рядко
# се променят при redesign — затова са най-надеждният източник.
# ===========================================================================

def extract_js_products(page) -> list[dict] | None:
    """
    Опитва да извлече продуктите от cc_page_data.products.
    Връща списък от dict-ове или None ако JS обектът не съществува.
    """
    try:
        data = page.evaluate("""() => {
            if (typeof cc_page_data !== 'undefined' &&
                cc_page_data.products &&
                cc_page_data.products.length > 0) {
                return cc_page_data.products;
            }
            return null;
        }""")
        return data
    except Exception as e:
        log.debug("cc_page_data not available: %s", e)
        return None


def process_js_product(item: dict, category_name: str, cursor) -> bool:
    name = (item.get("name") or "").strip()
    url = (item.get("url") or "").strip()
    if not name or not url:
        return False

    # cc_page_data понякога дава "" вместо None за празни полета
    raw_price = item.get("price")
    raw_discount = item.get("discount_price")
    if raw_discount in ("", None):
        raw_discount = None
    if raw_price in ("", None):
        raw_price = None

    try:
        price = float(raw_price) if raw_price is not None else None
        discount = float(raw_discount) if raw_discount is not None else None
    except (TypeError, ValueError):
        log.warning("Cannot parse prices for %r: price=%r, discount=%r",
                    name, raw_price, raw_discount)
        return False

    if price is None and discount is None:
        return False

    # ---------------------------------------------------------------
    # КЛЮЧОВА ЛОГИКА:
    # В T-Market за продукти продавани на бройка (шоколадчета, бутилки,
    # кисели млека и др.), cc_page_data ползва `price` за цена за единица
    # мярка (€/кг, €/л) и `discount_price` за реалната цена на продукта.
    # Това НЕ Е промоция.
    #
    # Реалните промоции в BG супермаркети рядко са >40-50% отстъпка.
    # Ако съотношението discount/regular е под 50%, почти сигурно е
    # per-unit confusion, не промоция.
    # ---------------------------------------------------------------
    if price is not None and discount is not None:
        ratio = discount / price if price > 0 else 0
        if ratio < 0.5:
            log.info(
                "Product '%s': implausible discount %.0f%% — "
                "treating discount_price (%s) as canonical price, "
                "ignoring 'price' (%s, probably per-unit reference).",
                name, ratio * 100, discount, price,
            )
            price_regular = discount
            price_discount = None
        else:
            price_regular = price
            price_discount = discount
    else:
        price_regular = price if price is not None else discount
        price_discount = None

    currency = item.get("currency", "EUR")
    js_category = (item.get("category") or "").strip()
    effective_category = js_category if js_category else category_name

    # --- Pipeline: clean → validate → load ---
    product_data = clean_product({
        "name":        name,
        "category":    effective_category,
        "product_url": url,
        "source_site": SOURCE_SITE,
    })
    price_data = clean_price({
        "price_regular":  price_regular,
        "price_discount": price_discount,
        "currency":       currency,
    })

    product_errors = validate_product(product_data)
    price_errors = validate_price_history(price_data)

    if product_errors or price_errors:
        log.warning(
            "Invalid JS data for '%s' — skipped. Errors: product=%s | price=%s",
            name, product_errors or {}, price_errors or {},
        )
        return False

    save_product_with_price(cursor, product_data, price_data)
    return True


def scrape_category_js(page, cursor, conn, category_name, slug) -> int | None:
    """
    НИВО 1: Извлича продукти от cc_page_data с URL-базирана пагинация.
    Връща общия брой успешни продукти, или None ако cc_page_data не е наличен
    (сигнал към caller-а да падне на Ниво 2).
    """
    page_num = 1
    total_success = 0
    prev_ids = set()

    while True:
        url = f"{BASE_URL}/category/{slug}"
        if page_num > 1:
            url += f"?page={page_num}"

        rate_limit()
        if not safe_goto(page, url):
            log.error("Failed to load %s after retries.", url)
            break

        # Изчакваме JS-а да зареди cc_page_data
        page.wait_for_timeout(2000)

        js_products = extract_js_products(page)

        if js_products is None:
            if page_num == 1:
                # cc_page_data изобщо не съществува → падаме на Ниво 2
                log.warning(
                    "cc_page_data not found for '%s' — falling back to DOM selectors.",
                    category_name,
                )
                return None
            else:
                # Имали сме го на предишни страници, но сега го няма → край
                break

        if not js_products:
            log.info("  Page %d: empty products array — end of category.", page_num)
            break

        # Проверка за дублиращи се продукти (край на пагинацията)
        current_ids = {item.get("id") for item in js_products if item.get("id")}
        if current_ids and current_ids == prev_ids:
            log.info("  Page %d: same products as previous — end of category.", page_num)
            break
        prev_ids = current_ids

        success = 0
        for item in js_products:
            try:
                if process_js_product(item, category_name, cursor):
                    success += 1
            except Exception as e:
                log.warning("Error processing JS product: %s", e)

        conn.commit()
        total_success += success
        log.info(
            "  [JS] Page %d: %d/%d products (commit)",
            page_num, success, len(js_products),
        )

        page_num += 1

    return total_success


# ===========================================================================
# НИВО 2: DOM-базирано извличане чрез CSS селектори (оригиналния подход)
# ===========================================================================

# ---------------------------------------------------------------------------
# Взаимодействие с браузъра
# ---------------------------------------------------------------------------

def accept_cookies(page):
    for selector in SELECTORS["cookie_accept"]:
        try:
            page.wait_for_selector(selector, timeout=3000)
            page.click(selector)
            page.wait_for_timeout(1500)
            log.info("Cookies accepted through: %s", selector)
            return
        except Exception:
            continue


def wait_for_loader(page):
    for selector in SELECTORS["loader"]:
        try:
            page.wait_for_selector(selector, state="detached", timeout=15000)
            return
        except Exception:
            continue


def wait_for_products(page, timeout: int = 30000) -> bool:
    """Изчаква продуктовите карти. Връща False ако нищо не се зареди."""
    for selector in SELECTORS["product_card"]:
        try:
            page.wait_for_selector(selector, timeout=timeout)
            return True
        except Exception:
            continue
    return False


# ---------------------------------------------------------------------------
# Парсване на продукт от DOM елемент
# ---------------------------------------------------------------------------

def parse_product_dom(product, category_name, cursor):
    """
    НИВО 2: Извлича данни от един DOM продуктов елемент.
    Връща True при успех, False при неуспех.
    """
    name_el = query_first(product, SELECTORS["product_name_link"])
    if not name_el:
        # Непознат layout — запазваме snapshot за диагностика
        html = product.inner_html()
        save_html_snapshot(html, "unknown_product_card")
        log.warning("No link found with product name. Snapshot saved.")
        return False

    name = name_el.inner_text().strip()
    href = name_el.get_attribute("href")
    if not href:
        log.warning("Product '%s' has no href attribute - skipped.", name)
        return False

    product_url = urljoin(BASE_URL, href)

    # --- Ценова логика ---
    old_price_el = query_first(product, SELECTORS["old_price"])
    discount_price_el = query_first(product, SELECTORS["discount_price"])

    if old_price_el and discount_price_el:
        price_regular = parse_price(old_price_el.inner_text())
        price_discount = parse_price(discount_price_el.inner_text())
    else:
        regular_price_el = query_first(product, SELECTORS["regular_price"])
        price_regular = parse_price(
            regular_price_el.inner_text() if regular_price_el else None
        )
        price_discount = None

    if price_regular is None:
        # Последен опит — regex върху целия текст на картата
        full_text = product.inner_text()
        prices = PRICE_PATTERN.findall(full_text)
        if prices:
            price_regular = float(prices[0].replace(",", "."))
            log.info(
                "Price for '%s' found using regex fallback: %s", name, price_regular
            )
        else:
            log.warning("No price found for '%s' (%s)", name, product_url)

    # --- Pipeline: clean → validate → load ---
    product_data = clean_product({
        "name":        name,
        "category":    category_name,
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


def scrape_category_dom(page, cursor, conn, category_name, slug) -> int | None:
    """
    НИВО 2: Извлича продукти чрез CSS селектори и DOM парсване.
    Връща броя успешни продукти, или None ако не може да намери нищо
    (сигнал за Ниво 3).
    """
    page_num = 1
    total_success = 0
    found_any_products = False

    while True:
        # Retry с увеличаващ се timeout при неуспех
        loaded = False
        for attempt in range(1, MAX_PAGE_RETRIES + 1):
            if wait_for_products(page, timeout=30000 * attempt):
                loaded = True
                break
            log.warning(
                "Attempt %d/%d: no product cards on page %d for '%s'. Reloading…",
                attempt, MAX_PAGE_RETRIES, page_num, category_name,
            )
            if attempt < MAX_PAGE_RETRIES:
                page.reload(timeout=60000)
                page.wait_for_timeout(3000)

        if not loaded:
            if not found_any_products:
                # Не сме намерили нито един продукт — падаме на Ниво 3
                log.warning(
                    "No product cards found for '%s' via DOM — falling back to heuristic.",
                    category_name,
                )
                save_html_snapshot(page.content(), f"no_products_{slug}_p{page_num}")
                return None
            break

        found_any_products = True
        wait_for_loader(page)

        # Намираме всички продуктови карти чрез fallback верига
        products = []
        for selector in SELECTORS["product_card"]:
            products = page.query_selector_all(selector)
            if products:
                break

        log.info("  [DOM] Page %d: %d products", page_num, len(products))

        success_count = 0
        for product in products:
            try:
                if parse_product_dom(product, category_name, cursor):
                    success_count += 1
            except Exception as e:
                log.exception("Error parsing product: %s", e)

        conn.commit()
        total_success += success_count
        log.info("  Successfully processed: %d / %d (commit)", success_count, len(products))

        # Пагинация
        next_button = query_first(page, SELECTORS["next_page"])
        if next_button:
            parent = next_button.evaluate("el => el.closest('li')?.className || ''")
            if "disabled" in parent:
                next_button = None

        if not next_button:
            log.info("  No next page button found - end of category.")
            break

        try:
            url_before = page.url
            page.evaluate("(el) => el.click()", next_button)
            rate_limit()
            wait_for_loader(page)

            if page.url == url_before:
                log.info("  URL not changed after click - end of category.")
                break

            page_num += 1
        except Exception as e:
            log.error("Error during pagination: %s", e)
            break

    return total_success


# ===========================================================================
# НИВО 3: Heuristic (regex) извличане от суровия HTML
#
# Последна мрежа: ако нито JS обектът, нито DOM селекторите работят,
# сканираме HTML-а за повтарящи се шаблони: линкове към /product/…
# с цена наблизо.
# ===========================================================================

# Regex за извличане на продуктови линкове с имена
PRODUCT_LINK_PATTERN = re.compile(
    r'<a[^>]+href="(/product/[^"]+)"[^>]*>([^<]+)</a>',
    re.IGNORECASE,
)

# Regex за цени в EUR формат близо до продукт
NEARBY_PRICE_PATTERN = re.compile(
    r'(\d{1,4}[.,]\d{2})\s*(?:€|EUR|лв)',
    re.IGNORECASE,
)


def scrape_category_heuristic(page, cursor, conn, category_name, slug) -> int:
    """
    НИВО 3: Извлича продукти чрез regex анализ на суровия HTML.
    Търси линкове към /product/… и цени в близост.
    """
    html = page.content()
    links = PRODUCT_LINK_PATTERN.findall(html)

    if not links:
        log.error(
            "[Heuristic] No product links found in HTML for '%s'. "
            "All extraction levels failed.",
            category_name,
        )
        save_html_snapshot(html, f"heuristic_fail_{slug}")
        return 0

    log.info("[Heuristic] Found %d product links for '%s'", len(links), category_name)

    # Търсим цени в HTML — създаваме карта позиция→цена
    price_matches = list(NEARBY_PRICE_PATTERN.finditer(html))

    success = 0
    seen_urls = set()

    for href, raw_name in links:
        product_url = urljoin(BASE_URL, href)
        if product_url in seen_urls:
            continue
        seen_urls.add(product_url)

        name = raw_name.strip()
        if not name or len(name) < 2:
            continue

        # Търсим най-близката цена след линка в HTML-а
        link_pos = html.find(href)
        price_regular = None
        if link_pos >= 0:
            # Гледаме в следващите 500 символа
            nearby_html = html[link_pos:link_pos + 500]
            price_match = NEARBY_PRICE_PATTERN.search(nearby_html)
            if price_match:
                price_regular = float(price_match.group(1).replace(",", "."))

        product_data = clean_product({
            "name":        name,
            "category":    category_name,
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

def scrape_category(context, cursor, conn, category_name, slug):
    """
    Скрейпва една категория чрез тристепенна стратегия:
      Ниво 1: cc_page_data JS обект (най-надеждно)
      Ниво 2: CSS селектори върху DOM (класически подход)
      Ниво 3: Regex heuristic върху суров HTML (последна мрежа)
    """
    log.info("Scraping: %s", category_name)

    page = context.new_page()

    # --- Ниво 1: JavaScript данни ---
    rate_limit()
    if not safe_goto(page, f"{BASE_URL}/category/{slug}"):
        log.error("Cannot load category page for '%s'.", category_name)
        page.close()
        return

    accept_cookies(page)
    page.wait_for_timeout(2000)

    result = scrape_category_js(page, cursor, conn, category_name, slug)
    if result is not None:
        log.info("  [JS] Total for '%s': %d products", category_name, result)
        page.close()
        return

    # --- Ниво 2: DOM селектори ---
    # Страницата вече е заредена от Ниво 1, продължаваме директно
    result = scrape_category_dom(page, cursor, conn, category_name, slug)
    if result is not None:
        log.info("  [DOM] Total for '%s': %d products", category_name, result)
        page.close()
        return

    # --- Ниво 3: Heuristic ---
    result = scrape_category_heuristic(page, cursor, conn, category_name, slug)
    log.info("  [Heuristic] Total for '%s': %d products", category_name, result)

    page.close()


# ---------------------------------------------------------------------------
# Главна функция
# ---------------------------------------------------------------------------

def scrape_tmarket():
    create_tables()
    conn = get_connection()
    cursor = conn.cursor()

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(
                headless=True,
                args=["--disable-blink-features=AutomationControlled"],
            )
            context = browser.new_context(
                # Реален user-agent на Chrome 131 на Windows 11
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/131.0.0.0 Safari/537.36"
                ),
                viewport={"width": 1366, "height": 768},
                java_script_enabled=True,
                extra_http_headers={
                    "Accept-Language": "bg-BG,bg;q=0.9,en;q=0.8",
                    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
                    "sec-ch-ua": '"Google Chrome";v="131", "Chromium";v="131", "Not_A Brand";v="24"',
                    "sec-ch-ua-mobile": "?0",
                    "sec-ch-ua-platform": '"Windows"',
                },
            )
            # Скрива webdriver флага — основният начин по който сайтовете засичат ботове
            context.add_init_script(
                "Object.defineProperty(navigator, 'webdriver', { get: () => undefined });"
            )

            for category_name, slug in CATEGORIES.items():
                try:
                    scrape_category(context, cursor, conn, category_name, slug)
                    conn.commit()
                    log.info("Commit after category: %s", category_name)
                except Exception as e:
                    log.error("Error in category '%s': %s", category_name, e)
                    conn.rollback()

            browser.close()
    finally:
        conn.close()

    log.info("Scraping completed successfully.")


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=[
            logging.FileHandler("scraper.log", encoding="utf-8"),
            logging.StreamHandler(),
        ],
    )
    scrape_tmarket()