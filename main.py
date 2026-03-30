import sys
import logging

from src.tmarket_scraper import scrape_tmarket
from src.lidl_scraper import scrape_lidl

log = logging.getLogger(__name__)


def run_tmarket():
    log.info("=== Стартиране: T-Market scraper ===")
    scrape_tmarket()


def run_lidl():
    log.info("=== Стартиране: Lidl scraper ===")
    scrape_lidl()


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

    if not args or "tmarket" in args:
        run_tmarket()

    if not args or "lidl" in args:
        run_lidl()

