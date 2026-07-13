import sys
import logging

from src.tmarket_scraper import scrape_tmarket
from src.lidl_scraper import scrape_lidl
from src.ebag_scraper import scrape_ebag

log = logging.getLogger(__name__)


def run_tmarket():
    log.info("=== Starting: T-Market scraper ===")
    scrape_tmarket()


def run_lidl():
    log.info("=== Starting: Lidl scraper ===")
    scrape_lidl()

def run_ebag():
    log.info("=== Starting: eBag scraper ===")
    scrape_ebag()


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=[
            logging.FileHandler("scraper.log", encoding="utf-8"),
            logging.StreamHandler(),
        ],
    )

    args = sys.argv[1:]
    failed = []

    if not args or "tmarket" in args:
        try:
            run_tmarket()
        except Exception as e:
            log.exception("T-Market scraper failed: %s", e)
            failed.append("tmarket")

    if not args or "lidl" in args:
        try:
            run_lidl()
        except Exception as e:
            log.exception("Lidl scraper failed: %s", e)
            failed.append("lidl")

    if not args or "ebag" in args:
        try:
            run_ebag()
        except Exception as e:
            log.exception("eBag scraper failed: %s", e)
            failed.append("ebag")

    if failed:
        log.error("Failed scrapers: %s", ", ".join(failed))
        sys.exit(1)

