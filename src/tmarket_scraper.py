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

    # Цената се извлича от текста на контейнера чрез parse_eur (числото
    # преди първия знак €), за да работи и за двете структури на T-Market:
    #   - с намаление: <span class="_product-price-compare"> + <del class="_product-price-old">
    #     (вътре bgn2eur-primary/secondary спанове)
    #   - без намаление: <span class="price">2,67 € / 5,22 лв.</span>

    # Стара (зачеркната) цена при намаление — целият <del> контейнер
    "old_price": [
        "del._product-price-old",
        "._product-price-old",
        "del.price-old",
    ],

    # Намалена (текуща) цена при намаление — compare контейнерът
    "discount_price": [
        "._product-price-compare",
        ".price-discount",
    ],

    # Цена без намаление — вътрешният ценови контейнер (единствена цена)
    "price_inner": [
        "._product-price:not(.has-discount) ._product-price-inner",
        "._product-price-inner",
        "._product-price",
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
#PRICE_PATTERN = re.compile(r"(\d+[.,]\d{2})")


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

def get_product_url(product) -> str | None:
    """
    Извлича продуктовия URL от картата - ключ за дедупликация в рамките
    на едно пускане. Използва същия източник като parse_product_dom
    (href на линка с името), за да съвпада с product_url в базата.
    """
    name_el = query_first(product, SELECTORS["product_name_link"])
    if not name_el:
        return None
    href = name_el.get_attribute("href")
    if not href:
        return None
    return urljoin(BASE_URL, href)

'''def parse_price(price_text: str | None) -> float | None:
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
    return None'''

def parse_eur(text: str | None) -> float | None:
    """
    Извлича стойността в EUR от ценови текст. EUR е числото непосредствено
    преди първия знак '€'. Работи и за двете структури на T-Market:
      "1,99 €"               → 1.99   (bgn2eur-primary-currency)
      "2,67 € / 5,22 лв."    → 2.67   (нова плоска структура span.price)
      " 2,46 € 4,81 лв. "    → 2.46   (зачеркнат/compare контейнер)
    Връща None ако няма €, така че никога не улавя левова стойност по грешка.
    """
    if not text:
        return None
    m = re.search(r"(\d+[.,]\d{2})\s*€", text)
    if m:
        return float(m.group(1).replace(",", "."))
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
            # domcontentloaded: не чакаме всички ресурси (картинки, скриптове),
            # а само DOM-а — продуктите се изчакват отделно с wait_for_products.
            # Паритет с lidl_scraper; default "load" причиняваше излишни timeout-и.
            response = page.goto(url, wait_until="domcontentloaded", timeout=60000)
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
# НИВО 1: DOM-базирано извличане чрез CSS селектори (основен подход)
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
    НИВО 1: Извлича данни от един DOM продуктов елемент.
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

    # --- Ценова логика (EUR-only) ---
    # T-Market показва EUR и BGN заедно; винаги четем само EUR (числото преди
    # първия €). Продукт с намаление има <del class="_product-price-old"> (стара
    # = редовна цена) и <span class="_product-price-compare"> (намалена). Иначе
    # има единствена цена във вътрешния контейнер.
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
        # Последна мрежа — само EUR (число преди €) върху целия текст на
        # картата. Никога не улавя левова стойност, дори при двойно обозначаване.
        full_text = product.inner_text()
        m = re.search(r"(\d+[.,]\d{2})\s*€", full_text)
        if m:
            price_regular = float(m.group(1).replace(",", "."))
            log.info(
                "Price for '%s' found using EUR regex fallback: %s", name, price_regular
            )
        else:
            log.warning("No EUR price found for '%s' (%s)", name, product_url)

    # --- Sanity check: per-unit price confusion ---
    # Per-unit цени (напр. цена/брой при кутия от 30 бонбона) са обикновено
    # < 10% от основната цена. Ако ratio-то е екстремно малко, най-вероятно
    # сме извлекли per-unit вместо основна цена — пропускаме за безопасност.
    if (price_regular and price_regular > 0
            and price_discount is not None
            and price_discount / price_regular < 0.10):
        log.warning(
            "Suspicious price ratio for '%s': regular=%.2f discount=%.2f "
            "(%.1f%%) — likely per-unit price confusion. Skipped.",
            name, price_regular, price_discount,
            100 * price_discount / price_regular,
        )
        save_html_snapshot(product.inner_html(), "suspicious_price_ratio")
        return False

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

    save_product_with_price(cursor, product_data, price_data,
                            extraction_level="dom")
    return True


def scrape_category_dom(page, cursor, conn, category_name, slug) -> int | None:
    """
    НИВО 1: Извлича продукти чрез CSS селектори и DOM парсване.

    Връща:
      - брой успешни продукти (>0) при нормално извличане
      - None при пълен провал (няма продуктови карти ИЛИ всички продукти
        са се провалили на парсване/валидация) — сигнал за Ниво 2 (heuristic)
    """
    page_num = 1
    total_success = 0
    found_any_products = False
    seen_ids: set[str] = set()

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

        log.info("  [DOM] Page %d: %d cards on page", page_num, len(products))

        success_count = 0
        skipped_seen = 0
        for product in products:
            # Пропускаме карти, вече видени в това пускане (повтарящ се блок),
            # за да не ги парсваме и пробваме за вмъкване многократно.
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

    # 0 успешно парснати продукти въпреки наличие на карти на страницата
    # обикновено означава, че селекторите вътре в картата са остарели —
    # връщаме None, за да активираме heuristic fallback-а в scrape_category.
    if total_success == 0:
        log.warning(
            "DOM found cards but parsed 0 products for '%s' — "
            "falling back to heuristic.",
            category_name,
        )
        return None

    return total_success


# ===========================================================================
# НИВО 2: Heuristic (regex) извличане от суровия HTML
#
# Последна мрежа: ако DOM селекторите не работят (напр. при значителна
# промяна в HTML структурата), сканираме HTML-а за повтарящи се шаблони:
# линкове към /product/… с цена наблизо.
# ===========================================================================

# Regex за извличане на продуктови линкове с имена.
# (.*?) + re.DOTALL вместо ([^<]+): реалните сайтове почти винаги влагат
# <span>/<div> в линка, а [^<]+ спира на първия '<' и не намира нищо.
PRODUCT_LINK_PATTERN = re.compile(
    r'<a[^>]+href="(/product/[^"]+)"[^>]*>(.*?)</a>',
    re.IGNORECASE | re.DOTALL,
)

_TAG_RE = re.compile(r"<[^>]+>")


def _strip_tags(text: str) -> str:
    """Премахва HTML тагове и колапсира интервалите — за имена от heuristic."""
    return re.sub(r"\s+", " ", _TAG_RE.sub(" ", text)).strip()


# Regex за цени близо до продукт — САМО EUR.
# Премахнато е 'лв': при двойното обозначаване (до 08.2026 г.) левовата
# стойност стои до евровата и regex-ът можеше да я улови и запише като
# EUR — тиха ~2x грешка в данните. По-добре никаква цена (валидаторът
# отхвърля записа), отколкото сгрешена.
NEARBY_PRICE_PATTERN = re.compile(
    r'(\d{1,4}[.,]\d{2})\s*(?:€|EUR)',
    re.IGNORECASE,
)


def scrape_category_heuristic(page, cursor, conn, category_name, slug) -> int:
    """
    НИВО 2: Извлича продукти чрез regex анализ на суровия HTML.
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

        name = _strip_tags(raw_name)
        # < 2: празно/боклук; > 200: уловен е цял HTML блок, не име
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


# ===========================================================================
# Оркестрация: опитва Ниво 1 (DOM) → Ниво 2 (Heuristic)
# ===========================================================================

def scrape_category(context, cursor, conn, category_name, slug):
    """
    Скрейпва една категория чрез двустепенна стратегия:
      Ниво 1: CSS селектори върху DOM (основен подход)
      Ниво 2: Regex heuristic върху суров HTML (последна мрежа)

    Heuristic нивото се активира само ако DOM селекторите не намерят
    нито един продукт — например при значителна промяна в HTML структурата.
    """
    log.info("Scraping: %s", category_name)

    page = context.new_page()
    try:
        rate_limit()
        if not safe_goto(page, f"{BASE_URL}/category/{slug}"):
            log.error("Cannot load category page for '%s'.", category_name)
            return

        accept_cookies(page)
        page.wait_for_timeout(2000)

        # --- Ниво 1: DOM селектори ---
        result = scrape_category_dom(page, cursor, conn, category_name, slug)
        if result is not None:
            log.info("  [DOM] Total for '%s': %d products", category_name, result)
            return

        # --- Ниво 2: Heuristic ---
        result = scrape_category_heuristic(page, cursor, conn, category_name, slug)
        log.info("  [Heuristic] Total for '%s': %d products", category_name, result)
    finally:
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