from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    browser = p.chromium.launch(headless=False)  # Стартира Chromium
    page = browser.new_page()
    page.goto("https://example.com")
    print("Заглавие на страницата:", page.title())
    browser.close()
