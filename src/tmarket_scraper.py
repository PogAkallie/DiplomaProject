from playwright.sync_api import sync_playwright
import re
import logging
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
# Парсване на продукт
# ---------------------------------------------------------------------------

def parse_product(product, category_name, cursor):
    """
    Извлича данни от един продуктов елемент.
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


# ---------------------------------------------------------------------------
# Scraping на категория
# ---------------------------------------------------------------------------

def scrape_category(context, cursor, conn, category_name, slug):
    log.info("Scraping: %s", category_name)

    page = context.new_page()
    page.goto(f"{BASE_URL}/category/{slug}", timeout=60000)
    accept_cookies(page)

    page_num = 1
    MAX_RETRIES = 3

    while True:
        # Retry с увеличаващ се timeout при неуспех
        loaded = False
        for attempt in range(1, MAX_RETRIES + 1):
            if wait_for_products(page, timeout=30000 * attempt):
                loaded = True
                break
            log.warning(
                "Attempt %d/%d: no product cards on page %d for '%s'. Reloading…",
                attempt, MAX_RETRIES, page_num, category_name,
            )
            if attempt < MAX_RETRIES:
                page.reload(timeout=60000)
                page.wait_for_timeout(3000)

        if not loaded:
            log.error(
                "No product cards found on page %d for '%s' after %d attempts. "
                "Probably the HTML structure has changed.",
                page_num, category_name, MAX_RETRIES,
            )
            save_html_snapshot(page.content(), f"no_products_{slug}_p{page_num}")
            break

        wait_for_loader(page)

        # Намираме всички продуктови карти чрез fallback верига
        products = []
        for selector in SELECTORS["product_card"]:
            products = page.query_selector_all(selector)
            if products:
                break

        log.info("  Page %d: %d products", page_num, len(products))

        success_count = 0
        for product in products:
            try:
                if parse_product(product, category_name, cursor):
                    success_count += 1
            except Exception as e:
                log.exception("Error parsing product: %s", e)

        # Commit след всяка страница
        conn.commit()
        log.info("  Successfully processed: %d / %d (commit)", success_count, len(products))

        # Пагинация
        next_button = query_first(page, SELECTORS["next_page"])

        # Проверяваме дали бутонът не е disabled (някои теми го показват, но го деактивират)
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
            page.wait_for_timeout(1500)
            wait_for_loader(page)

            # Ако URL-ът не се е сменил — сме на последната страница,
            # независимо дали next_button е намерен или не.
            if page.url == url_before:
                log.info("  URL not changed after click - end of category.")
                break

            page_num += 1
        except Exception as e:
            log.error("Error during pagination: %s", e)
            break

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