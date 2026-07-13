"""
ebag_scraper.py
Скрейпър за https://www.ebag.bg/

Архитектурен контекст (различен от T-Market и Lidl):
eBag е едностранично приложение (SPA) — първоначалният HTML документ,
който сървърът връща, е празна обвивка (<div id="store-root">) без
никакви продукти. Цялото съдържание се изгражда в браузъра от
JavaScript, който тегли данните от вътрешния JSON интерфейс на сайта:

    GET /categories/json
        → {"categories": [...], "category_relationships": [...]}
          пълното дърво от категории (id, parent_id, name, url_slug,
          index, is_visible_in_menu, is_in_pharmacy)

    GET /categories/{id}/products/json?page=N
        → {"count": ..., "next": ..., "previous": ..., "results": [...]}
          странирани продукти; всеки продукт носи готови ценови полета:
          price_eur (редовна цена в евро), current_price_eur (актуална,
          при промоция — намалената), is_promo, name, url_slug, id

Затова тук НЕ се обхожда DOM — вместо да възпроизвеждаме визуалния
слой (крехки CSS класове, бутони "Още от ..."), възпроизвеждаме
поточната линия за данни на самото приложение. Заявките се изпълняват
чрез fetch() ВЪТРЕ в отворената от Playwright страница: така те
споделят сесията, бисквитките и мрежовия отпечатък на истинския
браузър и минават през Cloudflare по същия начин като заявките на
реален потребител (сайтът е зад Cloudflare, както и T-Market).

Ключови проектни решения:
  1. Динамично откриване на категориите — конфигурира се САМО списък
     от най-горните 9 категории (по id). Всички подкатегории се
     извличат от /categories/json при всяко изпълнение, така че нови
     или преименувани подкатегории се отразяват автоматично.
  2. Обхождат се "листовите възли за листване" — категории без видими
     в менюто деца. Това повтаря собствената логика на приложението:
     то показва продуктов списък точно за такива възли. Продукт,
     срещнат в повече от една категория, се записва еднократно
     (дедупликация по product id в рамките на изпълнението).
  3. Никакви евристики върху цените — стойностите идват структурирани
     от източника. При липса на очаквано поле продуктът се пропуска с
     предупреждение (ненадеждни данни са по-вредни от липсващи).
  4. Явно сигнализиране на провал — при неуспех на дървото от
     категории или при нулев резултат функцията хвърля RuntimeError,
     така че main.py да завърши с код 1 и GitHub Actions да маркира
     изпълнението като неуспешно (урокът от T-Market: тихото
     изчерпване на опити крие загуба на данни).
  5. Запис (commit) след всяка категория — частичен успех се запазва
     дори ако изпълнението бъде прекъснато по-късно.

Бележка за региона: анонимната сесия получава подразбиращ се регион
на наличност (availability_region_id). Всички изпълнения са анонимни,
затова редът от цени е вътрешно консистентен във времето.

Ред на pipeline-а:
    scraper  →  cleaner  →  validator  →  loader  →  БД
"""

from playwright.sync_api import sync_playwright
import json
import logging
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse, parse_qs

from pipeline.cleaner import clean_product, clean_price
from pipeline.validator import validate_product, validate_price_history
from pipeline.loader import save_product_with_price
from database.database import get_connection, create_tables

# ---------------------------------------------------------------------------
# Конфигурация
# ---------------------------------------------------------------------------

BASE_URL = "https://www.ebag.bg"
SOURCE_SITE = "ebag"

# Най-горните категории, които наблюдаваме. Стойността е очакваното
# име — използва се само за журнала; действителното име винаги се
# чете от /categories/json. Подкатегориите НЕ се конфигурират тук —
# откриват се динамично при всяко изпълнение.
ROOT_CATEGORIES = {
    3:    "Плодове и зеленчуци",
    490:  "Месо и риба",
    2:    "Млечни и яйца",
    419:  "Колбаси и деликатеси",
    6:    "Специални храни",
    1095: "Замразени храни",
    5:    "Основни храни и консерви",
    5125: "Сладко и солено",
    7:    "Напитки",
}

# Директория за snapshot-и при неочаквани отговори (споделена с
# другите скрейпъри — качва се като debug artifact от workflow-а)
SNAPSHOT_DIR = Path("html_snapshots")

# Rate limiting — минимална пауза между заявки (секунди).
# JSON заявката е значително по-евтина за сървъра от зареждане на цяла
# страница (без изображения, стилове и скриптове), затова паузата е
# по-кратка от тази при обхождане на HTML страници.
REQUEST_DELAY = 1.0

# Retry конфигурация
MAX_RETRIES = 3

# Таймаут на една fetch заявка вътре в страницата (милисекунди)
FETCH_TIMEOUT_MS = 30000

# Предпазен ограничител: максимален брой страници за една категория.
# Защитава от безкраен цикъл, ако сървърът върне некоректен "next".
MAX_PAGES_PER_CATEGORY = 200

# Праг за допустим дял неуспешни категории. Над него изпълнението се
# счита за провалено (вероятна структурна промяна в API-то), под него —
# за частичен успех (временни грешки по мрежата).
MAX_FAILED_CATEGORY_RATIO = 0.5

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Селектори — използват се единствено за банера с бисквитки.
# Продуктите НЕ се извличат от DOM, затова други селектори няма.
# eBag използва Cookiebot; първо се търси бутонът "само необходими"
# (минимален отпечатък — без маркетингови бисквитки), после общият
# бутон за приемане като резервен вариант.
# ---------------------------------------------------------------------------

COOKIE_SELECTORS = [
    "#CybotCookiebotDialogBodyButtonDecline",
    "#CybotCookiebotDialogBodyLevelButtonLevelOptinAllowAll",
    "#CybotCookiebotDialogBodyButtonAccept",
    "button#onetrust-accept-btn-handler",
    "button[id*='accept']",
]


# ---------------------------------------------------------------------------
# Помощни функции
# ---------------------------------------------------------------------------

def rate_limit():
    """Пауза между заявки, за да не натоварваме сървъра."""
    time.sleep(REQUEST_DELAY)


def to_float(value) -> float | None:
    """
    Строго преобразуване към float. API-то връща цените като низове
    с десетична точка ("5.85"); всичко друго се отхвърля с None.
    Никакви евристики — при неочакван формат стойността се губи явно.
    """
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def save_json_snapshot(payload, label: str) -> None:
    """Записва JSON snapshot за диагностика при неочаквана структура."""
    SNAPSHOT_DIR.mkdir(exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    path = SNAPSHOT_DIR / f"{label}_{timestamp}.json"
    try:
        if isinstance(payload, str):
            path.write_text(payload, encoding="utf-8")
        else:
            path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        log.warning("JSON snapshot saved: %s", path)
    except Exception as e:
        log.warning("Unable to save JSON snapshot: %s", e)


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


def handle_cookie_banner(page) -> None:
    """Затваря банера с бисквитките, ако се появи (без да е критично)."""
    for selector in COOKIE_SELECTORS:
        try:
            page.wait_for_selector(selector, timeout=4000)
            page.click(selector)
            page.wait_for_timeout(1000)
            log.info("Cookie banner handled through: %s", selector)
            return
        except Exception:
            continue
    log.info("Cookie banner not found or already handled.")


# ---------------------------------------------------------------------------
# Достъп до JSON интерфейса ПРЕЗ страницата
#
# fetch() се изпълнява в контекста на отворената страница, а не от
# Python процеса: така заявката носи бисквитките, Referer и мрежовия
# отпечатък на реалния браузър — същото поведение като на приложението
# на eBag, което Cloudflare вече е пропуснал. GET заявките на самото
# приложение са обикновен fetch със credentials: "same-origin" (без
# специални заглавки) — възпроизвеждаме точно това.
# ---------------------------------------------------------------------------

_FETCH_JS = """
async (args) => {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), args.timeoutMs);
    try {
        const response = await fetch(args.url, {
            method: "GET",
            credentials: "same-origin",
            headers: { "Accept": "application/json" },
            signal: controller.signal,
        });
        const body = await response.text();
        return { ok: response.ok, status: response.status, body: body };
    } catch (e) {
        return { ok: false, status: 0, body: String(e) };
    } finally {
        clearTimeout(timer);
    }
}
"""


def fetch_json(page, url: str, retries: int = MAX_RETRIES) -> dict | list | None:
    """
    Изпълнява GET заявка към JSON интерфейса през страницата.
    Връща разкодирания JSON или None след изчерпване на опитите.

    Обработка на грешки:
      - 429 (rate limit)      → прогресивно по-дълго изчакване
      - 5xx (сървърна грешка) → кратко изчакване и повторен опит
      - друг код / не-JSON    → snapshot за диагностика и повторен опит
    """
    for attempt in range(1, retries + 1):
        rate_limit()
        try:
            result = page.evaluate(
                _FETCH_JS, {"url": url, "timeoutMs": FETCH_TIMEOUT_MS}
            )
        except Exception as e:
            log.warning("fetch failed for %s (attempt %d/%d): %s",
                        url, attempt, retries, e)
            time.sleep(REQUEST_DELAY * attempt)
            continue

        status = result.get("status", 0)
        body = result.get("body", "")

        if not result.get("ok"):
            log.warning("HTTP %s for %s (attempt %d/%d)",
                        status, url, attempt, retries)
            if status == 429:
                time.sleep(REQUEST_DELAY * attempt * 3)
            elif status in (500, 502, 503, 504):
                time.sleep(REQUEST_DELAY * attempt * 2)
            else:
                # 403 и подобни — вероятно Cloudflare предизвикателство;
                # кратка пауза и повторен опит, без да блокираме дълго.
                time.sleep(REQUEST_DELAY * attempt)
            continue

        try:
            return json.loads(body)
        except json.JSONDecodeError:
            # 200, но тялото не е JSON — най-вероятно страница-препятствие.
            log.warning("Non-JSON body (HTTP %s) for %s (attempt %d/%d)",
                        status, url, attempt, retries)
            save_json_snapshot(body[:200000], "ebag_non_json_response")
            time.sleep(REQUEST_DELAY * attempt)

    return None


# ---------------------------------------------------------------------------
# Дърво от категории
#
# /categories/json връща плосък списък; йерархията се възстановява по
# parent_id (първичното разположение на всяка категория). Полето
# category_relationships описва само вторични (дублирани) разположения
# в менюто и умишлено се игнорира — иначе едни и същи продукти биха се
# обхождали многократно.
# ---------------------------------------------------------------------------

def build_category_tree(payload: dict) -> tuple[dict, dict]:
    """
    Изгражда индекси на дървото от отговора на /categories/json.

    Връща:
      by_id    — {category_id: category_dict}
      children — {parent_id: [category_dict, ...]} сортирани по index

    Хвърля ValueError при неочаквана структура — това е фатално:
    без дървото не може да се определи какво да се обхожда.
    """
    if not isinstance(payload, dict) or "categories" not in payload:
        raise ValueError("Unexpected /categories/json structure: "
                         "missing 'categories' key")

    categories = payload["categories"]
    if not isinstance(categories, list) or not categories:
        raise ValueError("Unexpected /categories/json structure: "
                         "'categories' is not a non-empty list")

    by_id: dict = {}
    children: dict = {}
    for cat in categories:
        if not isinstance(cat, dict) or "id" not in cat:
            continue
        by_id[cat["id"]] = cat

    for cat in by_id.values():
        parent_id = cat.get("parent_id")
        if parent_id is not None:
            children.setdefault(parent_id, []).append(cat)

    for lst in children.values():
        lst.sort(key=lambda c: c.get("index") or 0)

    return by_id, children


def category_name(cat: dict) -> str:
    """Име на категория с резервни полета при липса."""
    return str(
        cat.get("name")
        or cat.get("name_bg")
        or cat.get("url_slug")
        or cat.get("id")
    ).strip()


def collect_listing_nodes(root_id: int, by_id: dict, children: dict) -> list:
    """
    Обхожда поддървото на root_id и връща списък от двойки
    (category_dict, верига_от_имена) за възлите, при които приложението
    показва продуктов списък.

    Правилото повтаря логиката на самото приложение: продуктов списък
    се показва за категория БЕЗ видими в менюто деца; категория С
    видими деца показва само карусели на децата си. Затова обхождаме
    видимите в менюто деца и събираме възлите без такива.

    Аптечните категории (is_in_pharmacy) са извън обхвата на
    изследването и се пропускат заедно с поддърветата си.
    """
    result = []
    visited: set = set()

    def walk(cat: dict, chain: list) -> None:
        cid = cat.get("id")
        if cid in visited:
            return  # защита срещу цикли в данните
        visited.add(cid)

        if cat.get("is_in_pharmacy"):
            return

        chain = chain + [category_name(cat)]
        visible_children = [
            c for c in children.get(cid, [])
            if c.get("is_visible_in_menu", True)
        ]
        if not visible_children:
            result.append((cat, chain))
        else:
            for child in visible_children:
                walk(child, chain)

    root = by_id.get(root_id)
    if root is None:
        return []
    walk(root, [])
    return result


# ---------------------------------------------------------------------------
# Странирано изтегляне на продуктите за една категория
# ---------------------------------------------------------------------------

def fetch_category_products(page, category_id: int) -> list | None:
    """
    Изтегля всички страници с продукти за дадена категория.

    Отговорът е стандартна странирана структура:
        {"count": N, "next": url|null, "previous": ..., "results": [...]}
    Следващата страница се определя от параметъра page в полето next.

    Връща списък от продуктови обекти, или None при провал
    (мрежова грешка или неочаквана структура) — извикващият решава
    как да отчете неуспеха.
    """
    products: list = []
    page_number = 1
    fetched_pages = 0

    while page_number is not None:
        if fetched_pages >= MAX_PAGES_PER_CATEGORY:
            log.warning(
                "Category %d exceeded %d pages — stopping (possible "
                "pagination loop).", category_id, MAX_PAGES_PER_CATEGORY,
            )
            break

        url = f"{BASE_URL}/categories/{category_id}/products/json?page={page_number}"
        payload = fetch_json(page, url)
        if payload is None:
            log.error("Failed to fetch page %d for category %d.",
                      page_number, category_id)
            return None

        if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
            log.error("Unexpected products payload for category %d.", category_id)
            save_json_snapshot(payload, f"ebag_bad_products_{category_id}")
            return None

        results = payload["results"]
        products.extend(results)
        fetched_pages += 1

        next_url = payload.get("next")
        next_page = None
        if next_url and results:
            try:
                query = parse_qs(urlparse(str(next_url)).query)
                next_page = int(query.get("page", [None])[0])
            except (TypeError, ValueError):
                log.warning("Cannot parse next page from %r — stopping.", next_url)
            else:
                # Номерата трябва строго да нарастват — иначе сървърът
                # ни връща в кръг и обхождането се прекратява явно.
                if next_page <= page_number:
                    log.warning(
                        "Non-increasing next page (%d → %s) for category %d "
                        "— stopping.", page_number, next_page, category_id,
                    )
                    next_page = None
        page_number = next_page

    return products


# ---------------------------------------------------------------------------
# Обработка на един продукт през pipeline-а
# ---------------------------------------------------------------------------

def process_api_product(item: dict, category_label: str, cursor) -> bool:
    """
    Преобразува продуктов обект от API-то към схемата на проекта и го
    прекарва през cleaner → validator → loader. Връща True при успех.

    Съответствие на ценовите полета:
      price_eur         → price_regular   (редовна цена в евро)
      current_price_eur → price_discount  (само когато е строго
                                           по-ниска от редовната —
                                           т.е. активна промоция)

    Когато current_price_eur съвпада с price_eur, промоция няма и
    price_discount остава NULL — същата семантика като при Lidl.
    """
    if not isinstance(item, dict):
        return False

    name = (item.get("name") or item.get("name_bg")
            or item.get("name_en") or "").strip()
    product_id = item.get("id")
    if not name or product_id is None:
        log.warning("Product without name or id — skipped (id=%r).", product_id)
        return False

    slug = (item.get("url_slug") or "").strip().strip("/")
    if slug:
        product_url = f"{BASE_URL}/{slug}/{product_id}"
    else:
        # Резервен, но стабилен между изпълненията идентификатор
        product_url = f"{BASE_URL}/products/{product_id}"

    price_regular = to_float(item.get("price_eur"))
    price_current = to_float(item.get("current_price_eur"))

    if price_regular is None and price_current is None:
        log.warning("No EUR price for '%s' (id=%s) — skipped.", name, product_id)
        return False

    if price_regular is None:
        # Липсва редовната цена — актуалната поема ролята ѝ, без да
        # твърдим, че има промоция (информацията липсва в източника).
        price_regular = price_current
        price_discount = None
    elif price_current is not None and price_current < price_regular:
        price_discount = price_current
    elif price_current is not None and price_current > price_regular:
        # Актуалната цена е по-висока от обявената редовна — записваме
        # това, което потребителят реално плаща, без промоция.
        log.warning(
            "current_price_eur (%.2f) > price_eur (%.2f) for '%s' — "
            "using current as regular.", price_current, price_regular, name,
        )
        price_regular = price_current
        price_discount = None
    else:
        price_discount = None

    # Кръстосана проверка с флага на източника — само за журнала.
    if item.get("is_promo") and price_discount is None:
        log.debug("is_promo=True but no lower price for '%s' (id=%s).",
                  name, product_id)

    # --- Pipeline: clean → validate → load ---
    product_data = clean_product({
        "name":        name,
        "category":    category_label,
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
            "Invalid data for '%s' (%s) — skipped. Errors: product=%s | price=%s",
            name, product_url, product_errors or {}, price_errors or {},
        )
        return False

    save_product_with_price(cursor, product_data, price_data,
                            extraction_level="api")
    return True


# ===========================================================================
# Оркестрация
# ===========================================================================

def scrape_ebag():
    """
    Пълно изпълнение: сесия през Playwright → дърво от категории →
    странирано изтегляне по категории → запис в БД.

    Хвърля RuntimeError при фатален проблем (недостъпен сайт, счупена
    структура на API-то, нулев резултат или мнозинство провалени
    категории), за да завърши main.py с код 1 и GitHub Actions да
    отчете изпълнението като неуспешно.
    """
    create_tables()
    conn = get_connection()
    cursor = conn.cursor()

    total_saved = 0
    total_seen = 0
    nodes_total = 0
    failed_categories: list[str] = []
    seen_product_ids: set = set()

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
                },
            )
            context.add_init_script(
                "Object.defineProperty(navigator, 'webdriver', { get: () => undefined });"
            )
            page = context.new_page()

            try:
                # --- 1. Установяване на сесия (Cloudflare, бисквитки) ---
                log.info("Opening: %s", BASE_URL)
                if not safe_goto(page, BASE_URL + "/"):
                    raise RuntimeError(
                        "Cannot open eBag homepage — session not established."
                    )
                page.wait_for_timeout(3000)
                handle_cookie_banner(page)

                # --- 2. Дърво от категории (динамично откриване) ---
                log.info("Fetching category tree…")
                tree_payload = fetch_json(page, BASE_URL + "/categories/json")
                if tree_payload is None:
                    raise RuntimeError("Cannot fetch /categories/json.")
                try:
                    by_id, children = build_category_tree(tree_payload)
                except ValueError as e:
                    save_json_snapshot(tree_payload, "ebag_bad_category_tree")
                    raise RuntimeError(f"Category tree parse failed: {e}") from e
                log.info("Category tree loaded: %d categories.", len(by_id))

                # --- 3. Възли за обхождане под наблюдаваните категории ---
                listing_nodes: list = []
                for root_id, expected_name in ROOT_CATEGORIES.items():
                    nodes = collect_listing_nodes(root_id, by_id, children)
                    if not nodes:
                        log.error(
                            "Root category %d (%s) missing from tree or empty.",
                            root_id, expected_name,
                        )
                        failed_categories.append(f"root:{root_id}")
                        continue
                    actual_name = category_name(by_id[root_id])
                    if actual_name != expected_name:
                        log.warning(
                            "Root category %d renamed: expected '%s', got '%s'.",
                            root_id, expected_name, actual_name,
                        )
                    log.info("Root '%s' (%d): %d listing nodes.",
                             actual_name, root_id, len(nodes))
                    listing_nodes.extend(nodes)

                if not listing_nodes:
                    raise RuntimeError(
                        "No listing nodes found for any root category — "
                        "category tree structure has likely changed."
                    )
                nodes_total = len(listing_nodes)
                log.info("Total listing nodes to scrape: %d", nodes_total)

                # --- 4. Обхождане: изтегляне → pipeline → commit ---
                for position, (cat, chain) in enumerate(listing_nodes, start=1):
                    category_label = " / ".join(chain)
                    cid = cat["id"]

                    products = fetch_category_products(page, cid)
                    if products is None:
                        failed_categories.append(f"{cid}:{category_label}")
                        continue

                    new_saved = 0
                    for item in products:
                        pid = item.get("id") if isinstance(item, dict) else None
                        if pid is not None:
                            if pid in seen_product_ids:
                                continue  # вече записан през друга категория
                            seen_product_ids.add(pid)
                        total_seen += 1
                        try:
                            if process_api_product(item, category_label, cursor):
                                new_saved += 1
                        except Exception as e:
                            log.warning("Error processing product (id=%r): %s",
                                        pid, e)

                    total_saved += new_saved
                    conn.commit()
                    log.info(
                        "  [%d/%d] %s — products: %d, new saved: %d "
                        "(total: %d)",
                        position, len(listing_nodes), category_label,
                        len(products), new_saved, total_saved,
                    )

            finally:
                page.close()
                browser.close()

        # --- 5. Равносметка и явно сигнализиране на провал ---
        log.info(
            "eBag summary: saved=%d, seen=%d, failed categories=%d",
            total_saved, total_seen, len(failed_categories),
        )
        if failed_categories:
            log.error("Failed categories: %s", "; ".join(failed_categories))

        if total_saved == 0:
            raise RuntimeError(
                "eBag scraper saved 0 products — treating run as failed."
            )

        # Мнозинство провалени категории → структурен проблем в API-то,
        # а не мрежов шум. Изпълнението се отчита като неуспешно, макар
        # частичните данни вече да са записани (commit след категория).
        node_failures = [
            f for f in failed_categories if not f.startswith("root:")
        ]
        if nodes_total and len(node_failures) / nodes_total > MAX_FAILED_CATEGORY_RATIO:
            raise RuntimeError(
                f"eBag scraper: {len(node_failures)} of {nodes_total} "
                "categories failed — likely structural change in the API."
            )
    finally:
        conn.close()

    log.info("eBag scraping completed.")


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=[
            logging.FileHandler("scraper.log", encoding="utf-8"),
            logging.StreamHandler(),
        ],
    )
    scrape_ebag()