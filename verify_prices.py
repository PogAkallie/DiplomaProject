"""
Контролна проверка на цените (т. 7.1).

Скриптът се стартира от коренната директория на копието на проекта веднага
след контролното изпълнение на python main.py lidl ebag. Той:

1. чете products.db (само за четене) и взема записите от последния ден на
   извличане, като по подразбиране изисква този ден да е днешният, за да не провери стари записи
2. подбира случайно, с фиксирано начално число, по 10 записа от eBag и от
   Lidl в три групи (3 на редовна цена, 3 в промоция и 4 опаковки с цена
   за единица мярка)
3. отваря страницата на всеки подбран продукт със същите настройки на
   браузъра като извличащите модули и запазва снимка на екрана, HTML кода и
   видимия текст на страницата заедно с момента на запазването;
4. записва таблица selection.csv с цените от базата и имената на файловете,
   която после се попълва с обявените цени от снимките
"""

import argparse
import csv
import logging
import random
import re
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

SEED = 20261202
GROUP_SIZES = {"regular": 3, "promo": 3, "unit": 4}
STORES = ("ebag", "lidl")
REQUEST_DELAY = 2.0

# Количество в наименованието, например "500 г", "1,5 л", "400g".
QUANTITY_RE = re.compile(
    r"\d+(?:[.,]\d+)?\s?(?:кг|гр|г|мл|л|kg|g|ml|l)(?![а-яa-z])",
    re.IGNORECASE,
)

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/146.0.0.0 Safari/537.36 Edg/146.0.0.0"
)

FALLBACK_COOKIES = {
    "ebag": [
        "#CybotCookiebotDialogBodyButtonDecline",
        "#CybotCookiebotDialogBodyLevelButtonLevelOptinAllowAll",
        "#CybotCookiebotDialogBodyButtonAccept",
        "button#onetrust-accept-btn-handler",
        "button[id*='accept']",
    ],
    "lidl": [
        "button#onetrust-accept-btn-handler",
        "#onetrust-accept-btn-handler",
        "button[id*='accept']",
        "#CybotCookiebotDialogBodyButtonAccept",
    ],
}

log = logging.getLogger("verify_prices")


def cookie_selectors(project: Path) -> dict:
    sys.path.insert(0, str(project))
    out = dict(FALLBACK_COOKIES)
    try:
        from src.ebag_scraper import COOKIE_SELECTORS
        out["ebag"] = list(COOKIE_SELECTORS)
    except Exception as e:  
        log.info("eBag cookie selectors from fallback list (%s)", e)
    try:
        from src.lidl_scraper import SELECTORS
        out["lidl"] = list(SELECTORS["cookie_accept"])
    except Exception as e:  
        log.info("Lidl cookie selectors from fallback list (%s)", e)
    return out


def load_records(db_path: Path, store: str, day: str) -> list[dict]:
    conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        SELECT p.id AS product_id, p.name, p.product_url, p.category,
               ph.id AS price_id, ph.price_regular, ph.price_discount,
               ph.currency, ph.extraction_level, ph.scraped_at
        FROM price_history ph
        JOIN products p ON p.id = ph.product_id
        WHERE p.source_site = ? AND date(ph.scraped_at) = ?
        ORDER BY ph.id
        """,
        (store, day),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def last_day(db_path: Path) -> dict:
    conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    out = {}
    for store in STORES:
        out[store] = conn.execute(
            """
            SELECT max(date(ph.scraped_at))
            FROM price_history ph JOIN products p ON p.id = ph.product_id
            WHERE p.source_site = ?
            """,
            (store,),
        ).fetchone()[0]
    conn.close()
    return out


def select_sample(records: list[dict], rng: random.Random) -> list[dict]:
    #Подбира 3 записа на редовна цена, 3 в промоция и 4 с цена за мярка
    promo = [r for r in records if r["price_discount"] is not None]
    regular = [r for r in records if r["price_discount"] is None]

    chosen: list[dict] = []
    used: set = set()

    def take(pool, n, group, note=""):
        pool = [r for r in pool if r["price_id"] not in used]
        picked = rng.sample(pool, min(n, len(pool)))
        for r in picked:
            used.add(r["price_id"])
            chosen.append({**r, "group": group, "group_note": note})
        return len(picked)

    take(promo, GROUP_SIZES["promo"], "promo")

    with_qty = [r for r in regular if QUANTITY_RE.search(r["name"] or "")]
    got = take(with_qty, GROUP_SIZES["unit"], "unit", "quantity in the name")
    if got < GROUP_SIZES["unit"]:
        take(regular, GROUP_SIZES["unit"] - got, "unit",
             "without quantity in the name, the price per unit is checked on the page")

    take(regular, GROUP_SIZES["regular"], "regular")
    return chosen


def accept_cookies(page, selectors: list[str]) -> str:
    for sel in selectors:
        try:
            page.wait_for_selector(sel, timeout=3000)
            page.click(sel)
            page.wait_for_timeout(1000)
            return sel
        except Exception:
            continue
    return ""


def capture(sample: list[dict], out_dir: Path, cookies: dict) -> None:
    from playwright.sync_api import sync_playwright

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
            user_agent=USER_AGENT,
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
        cookies_done: set = set()

        for item in sample:
            stem = f"{item['nr']:02d}_{item['store']}_{item['group']}"
            try:
                resp = page.goto(item["product_url"], wait_until="domcontentloaded",
                                 timeout=60000)
                item["http_status"] = resp.status if resp else ""
                try:
                    page.wait_for_load_state("networkidle", timeout=15000)
                except Exception:  # noqa: BLE001
                    pass
                if item["store"] not in cookies_done:
                    used = accept_cookies(page, cookies[item["store"]])
                    log.info("%s cookies: %s", item["store"], used or "no banner")
                    cookies_done.add(item["store"])
                page.wait_for_timeout(3000)

                item["captured_at_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
                item["final_url"] = page.url
                page.screenshot(path=str(out_dir / f"{stem}.png"), full_page=False)
                (out_dir / f"{stem}.html").write_text(page.content(), encoding="utf-8")
                (out_dir / f"{stem}.txt").write_text(page.inner_text("body"), encoding="utf-8")
                item["files"] = f"{stem}.png / .html / .txt"
                log.info("[%02d] %s %s - saved", item["nr"], item["store"], item["name"])
            except Exception as e:  # noqa: BLE001
                item["error"] = str(e)[:300]
                log.warning("[%02d] %s %s - error: %s", item["nr"], item["store"],
                            item["name"], e)
            time.sleep(REQUEST_DELAY)

        browser.close()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project", default=".", help="root of the project copy (by default the current folder)")
    ap.add_argument("--out", default=None, help="folder for the results")
    ap.add_argument("--date", default=None, help="date of extraction YYYY-MM-DD (by default today in UTC)")
    ap.add_argument("--seed", type=int, default=SEED)
    ap.add_argument("--dry-run", action="store_true", help="only sampling, no browser")
    args = ap.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

    project = Path(args.project).resolve()
    db_path = project / "products.db"
    if not db_path.exists():
        log.error("Could not find %s. Please run the script from the project copy.", db_path)
        return 1

    day = args.date or datetime.now(timezone.utc).date().isoformat()
    last = last_day(db_path)
    for store in STORES:
        if last[store] != day:
            log.error("The latest fetch for %s is from %s, not from %s. "
                      "Please run the control execution first (python main.py lidl ebag).",
                      store, last[store], day)
            return 1

    rng = random.Random(args.seed)
    sample: list[dict] = []
    for store in STORES:
        records = load_records(db_path, store, day)
        picked = select_sample(records, rng)
        log.info("%s: %d records on %s, %d selected", store, len(records), day, len(picked))
        for r in picked:
            r["store"] = store
            r["records_that_day"] = len(records)
        sample.extend(picked)
    for i, r in enumerate(sample, start=1):
        r["nr"] = i

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    out_dir = Path(args.out).resolve() if args.out else project / "kontrolna_proverka"
    out_dir = out_dir / f"proverka_{stamp}"
    out_dir.mkdir(parents=True, exist_ok=True)

    if not args.dry_run:
        capture(sample, out_dir, cookie_selectors(project))

    fields = [
        "nr", "store", "group", "group_note", "name", "category", "product_url",
        "final_url", "http_status", "scraped_at", "captured_at_utc",
        "price_regular", "price_discount", "currency", "extraction_level",
        "product_id", "price_id", "records_that_day", "files", "error",
        "shown_regular", "shown_promo", "shown_unit_price", "match", "note",
    ]
    with open(out_dir / "selection.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore", delimiter=";")
        w.writeheader()
        for r in sample:
            w.writerow(r)

    (out_dir / "README.txt").write_text(
        "Control Check of Prices, p. 7.1\n"
        f"Date of Extraction (UTC): {day}\n"
        f"Initial Number of Sampling: {args.seed}\n"
        f"Store Groups: {GROUP_SIZES}\n"
        "Sampling: Random from all records of the store for the day. The promo group contains records with "
        "promotional prices, the unit group contains records without promotion with quantity in "
        "the name (if missing, they are filled with remaining records without promotion), "
        "the regular group contains the remaining records without promotion.\n"
        "The shown_* columns are filled with the images.\n",
        encoding="utf-8",
    )
    log.info("Done: %s", out_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
