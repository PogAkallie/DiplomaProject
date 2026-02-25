from browser_setup import start_browser
from lidl_scraper import scrape_lild
from tmarket_scraper import scrape_tmarket
from bulmag_scraper import scrape_bulmag

def main():
    browser, playwright = start_browser(headless=False)

    try:
        data = []
        data += scrape_lild(browser)
        data += scrape_tmarket(browser)
        data += scrape_bulmag(browser)
        print("Събрани резултати:", data)
    finally:
        browser.close()
        playwright.stop()

if __name__ == "__main__":
    main()
