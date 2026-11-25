from playwright.sync_api import sync_playwright
import re
import logging
import time
from datetime import datetime, timezone
from urllib.parse import urljoin
from pathlib import Path

from pipeline.cleaner import clean_product, clean_price
from pipeline.validator import validate_product, validate_price_history
from pipeline.loader import save_product_with_price
from database.database import get_connection, create_tables

BASE_URL = "https://tmarketonline.bg"
SOURCE_SITE = "tmarket"

SNAPSHOT_DIR = Path("html_snapshots")

REQUEST_DELAY = 2.0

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

SELECTORS = {
    "product_card": [
        "div._product",
        "div.product-card",
        "article.product",
        "[data-product]",
    ],

    "product_name_link": [
        "h3._product-name-tag a",
        "h2._product-name-tag a",
        ".product-name a",
        ".product-title a",
        "a[href*='/product/']",
    ],

    "old_price": [
        "del._product-price-old",
        "._product-price-old",
        "del.price-old",
    ],

    "discount_price": [
        "._product-price-compare",
        ".price-discount",
    ],

    "price_inner": [
        "._product-price:not(.has-discount) ._product-price-inner",
        "._product-price-inner",
        "._product-price",
    ],

    "cookie_accept": [
        "button.js-cookies-accept",
        "button#accept-cookies",
        "button[data-accept-cookies]",
        ".cookie-accept",
    ],

    "loader": [
        "div.js-loading-products.loader-container",
        "div.loading-overlay",
        ".loader",
    ],

    "next_page": [
        "li.next:not(.disabled) a",
        "li.page-item.next:not(.disabled) a",
    ],
}

def query_first(element, selector_list):
    for selector in selector_list:
        try:
            el = element.query_selector(selector)
            if el:
                return el
        except Exception:
            continue
    return None

def get_product_url(product) -> str | None:
    name_el = query_first(product, SELECTORS["product_name_link"])
    if not name_el:
        return None
    href = name_el.get_attribute("href")
    if not href:
        return None
    return urljoin(BASE_URL, href)

def parse_eur(text: str | None) -> float | None:
    if not text:
        return None
    m = re.search(r"(\d+[.,]\d{2})\s*€", text)
    if m:
        return float(m.group(1).replace(",", "."))
    return None

def save_html_snapshot(html: str, label: str) -> None:
    SNAPSHOT_DIR.mkdir(exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    path = SNAPSHOT_DIR / f"{label}_{timestamp}.html"
    path.write_text(html, encoding="utf-8")
    log.warning("HTML snapshot saved: %s", path)


def rate_limit():
    time.sleep(REQUEST_DELAY)


def safe_goto(page, url: str, retries: int = MAX_PAGE_RETRIES) -> bool:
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


# НИВО 1: DOM-базирано извличане чрез CSS селектори (основен подход)

# Взаимодействие с браузъра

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
    for selector in SELECTORS["product_card"]:
        try:
            page.wait_for_selector(selector, timeout=timeout)
            return True
        except Exception:
            continue
    return False



def parse_product_dom(product, category_name, cursor):
    name_el = query_first(product, SELECTORS["product_name_link"])
    if not name_el:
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

    # Ценова логика
    old_price_el = query_first(product, SELECTORS["old_price"])
    discount_price_el = query_first(product, SELECTORS["discount_price"])

    if old_price_el and discount_price_el:
        price_regular = parse_eur(old_price_el.inner_text())
        price_discount = parse_eur(discount_price_el.inner_text())
    else:
        price_el = query_first(product, SELECTORS["price_inner"])
        price_regular = parse_eur(price_el.inner_text() if price_el else None)
        price_discount = None

    if price_regular is None:
        full_text = product.inner_text()
        m = re.search(r"(\d+[.,]\d{2})\s*€", full_text)
        if m:
            price_regular = float(m.group(1).replace(",", "."))
            log.info(
                "Price for '%s' found using EUR regex fallback: %s", name, price_regular
            )
        else:
            log.warning("No EUR price found for '%s' (%s)", name, product_url)

    # check: per-unit price confusion
    if (price_regular and price_regular > 0
            and price_discount is not None
            and price_discount / price_regular < 0.10):
        log.warning(
            "Suspicious price ratio for '%s': regular=%.2f discount=%.2f "
            "(%.1f%%) - likely per-unit price confusion. Skipped.",
            name, price_regular, price_discount,
            100 * price_discount / price_regular,
        )
        save_html_snapshot(product.inner_html(), "suspicious_price_ratio")
        return False

    # Pipeline: clean -> validate -> load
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
            "Invalid data for '%s' (%s) - skipped. Errors: product=%s | price=%s",
            name, product_url, product_errors or {}, price_errors or {},
        )
        return False

    save_product_with_price(cursor, product_data, price_data,
                            extraction_level="dom")
    return True


def scrape_category_dom(page, cursor, conn, category_name, slug) -> int | None:
    page_num = 1
    total_success = 0
    found_any_products = False
    seen_ids: set[str] = set()

    while True:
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
                log.warning(
                    "No product cards found for '%s' via DOM - falling back to heuristic.",
                    category_name,
                )
                save_html_snapshot(page.content(), f"no_products_{slug}_p{page_num}")
                return None
            break

        found_any_products = True
        wait_for_loader(page)

        products = []
        for selector in SELECTORS["product_card"]:
            products = page.query_selector_all(selector)
            if products:
                break

        log.info("  [DOM] Page %d: %d cards on page", page_num, len(products))

        success_count = 0
        skipped_seen = 0
        for product in products:
            product_url = get_product_url(product)
            if product_url and product_url in seen_ids:
                skipped_seen += 1
                continue
            if product_url:
                seen_ids.add(product_url)

            try:
                if parse_product_dom(product, category_name, cursor):
                    success_count += 1
            except Exception as e:
                log.exception("Error parsing product: %s", e)

        conn.commit()
        total_success += success_count
        new_cards = len(products) - skipped_seen
        log.info(
            "  Page %d: %d new cards, %d saved, %d repeated-on-page skipped (commit)",
            page_num, new_cards, success_count, skipped_seen,
        )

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

    if total_success == 0:
        log.warning(
            "DOM found cards but parsed 0 products for '%s' - "
            "falling back to heuristic.",
            category_name,
        )
        return None

    return total_success

# НИВО 2: Heuristic (regex) извличане от суровия HTML

PRODUCT_LINK_PATTERN = re.compile(
    r'<a[^>]+href="(/product/[^"]+)"[^>]*>(.*?)</a>',
    re.IGNORECASE | re.DOTALL,
)

_TAG_RE = re.compile(r"<[^>]+>")


def _strip_tags(text: str) -> str:
    """Премахва HTML тагове и колапсира интервалите - за имена от heuristic."""
    return re.sub(r"\s+", " ", _TAG_RE.sub(" ", text)).strip()


NEARBY_PRICE_PATTERN = re.compile(
    r'(\d{1,4}[.,]\d{2})\s*(?:€|EUR)',
    re.IGNORECASE,
)


def scrape_category_heuristic(page, cursor, conn, category_name, slug) -> int:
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

    price_matches = list(NEARBY_PRICE_PATTERN.finditer(html))

    success = 0
    seen_urls = set()

    for href, raw_name in links:
        product_url = urljoin(BASE_URL, href)
        if product_url in seen_urls:
            continue
        seen_urls.add(product_url)

        name = _strip_tags(raw_name)
        if not name or len(name) < 2 or len(name) > 200:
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

        save_product_with_price(cursor, product_data, price_data,
                                extraction_level="heuristic")
        success += 1

    conn.commit()
    log.info("[Heuristic] Successfully processed: %d / %d", success, len(seen_urls))
    return success


# опитва Ниво 1 (DOM) после Ниво 2 (Heuristic)

def scrape_category(context, cursor, conn, category_name, slug):
    log.info("Scraping: %s", category_name)

    page = context.new_page()
    try:
        rate_limit()
        if not safe_goto(page, f"{BASE_URL}/category/{slug}"):
            log.error("Cannot load category page for '%s'.", category_name)
            return

        accept_cookies(page)
        page.wait_for_timeout(2000)

        # Ниво 1
        result = scrape_category_dom(page, cursor, conn, category_name, slug)
        if result is not None:
            log.info("  [DOM] Total for '%s': %d products", category_name, result)
            return

        # Ниво 2
        result = scrape_category_heuristic(page, cursor, conn, category_name, slug)
        log.info("  [Heuristic] Total for '%s': %d products", category_name, result)
    finally:
        page.close()


# Главна функция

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
            # Скрива webdriver флага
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