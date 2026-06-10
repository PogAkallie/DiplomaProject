"""
validator.py
Валидира скрейпнати данни преди вмъкване в таблиците `products` и `price_history`.
Връща dict {field: message} — празен dict означава "всичко е наред".

Важно разграничение:
  - Валидират се само полета, които идват от сайта (скрейпнати данни).
  - НЕ се валидират: product_id (генериран от БД), scraped_at (генериран от кода).
  - Работи с всеки скрейпър — подай dict с нужните полета.
"""

from urllib.parse import urlparse


# ---------------------------------------------------------------------------
# Помощни функции
# ---------------------------------------------------------------------------

def _is_valid_url(url: str) -> bool:
    """Проверява дали URL-ът има схема (http/https) и мрежов адрес."""
    try:
        parsed = urlparse(url)
        return parsed.scheme in ("http", "https") and bool(parsed.netloc)
    except Exception:
        return False


def _is_non_negative_number(value) -> bool:
    """Проверява дали стойността е число >= 0. Bool не е валидна цена."""
    # bool е подклас на int — float(True) == 1.0 би минало проверката.
    if isinstance(value, bool):
        return False
    try:
        return float(value) >= 0
    except (TypeError, ValueError):
        return False


# ---------------------------------------------------------------------------
# Валидатор за `products`
# ---------------------------------------------------------------------------

def validate_product(data: dict) -> dict:
    """
    Валидира скрейпнати данни за продукт.

    Задължителни (идват от сайта): name, product_url, source_site
    Незадължителни:                category

    Връща dict с грешки — ако е празен, данните са валидни.

    Пример:
        errors = validate_product({
            "name": "Продукт",
            "product_url": "https://example.com/product/1",
            "source_site": "example.com",
            "category": "Категория",  # незадължително
        })
    """
    errors = {}

    # --- name ---
    name = data.get("name")
    if not name or not str(name).strip():
        errors["name"] = "Required field 'name' is missing or empty."

    # --- product_url ---
    product_url = data.get("product_url")
    if not product_url or not str(product_url).strip():
        errors["product_url"] = "Required field 'product_url' is missing or empty."
    elif not _is_valid_url(str(product_url)):
        errors["product_url"] = (
            f"Invalid URL '{product_url}'. Must start with http:// or https://."
        )

    # --- source_site ---
    source_site = data.get("source_site")
    if not source_site or not str(source_site).strip():
        errors["source_site"] = "Required field 'source_site' is missing or empty."

    # --- category (незадължително, но ако е подадено — не трябва да е само whitespace) ---
    category = data.get("category")
    if category is not None and not str(category).strip():
        errors["category"] = "Required field 'category' is missing or empty."

    return errors


# ---------------------------------------------------------------------------
# Валидатор за `price_history`
# ---------------------------------------------------------------------------

def validate_price_history(data: dict) -> dict:
    """
    Валидира скрейпнати ценови данни.

    Валидирани полета (идват от сайта):
      - price_regular   — незадължително, но поне едно от двете трябва да присъства
      - price_discount  — незадължително
      - currency        — незадължително, ако е подадено не трябва да е празно

    НЕ се валидират (генерират се от кода, не от сайта):
      - product_id  → присвоява се от БД след INSERT
      - scraped_at  → datetime.utcnow() в скрейпъра

    Бизнес правила:
      - Поне едно от price_regular / price_discount трябва да е подадено.
      - И двете цени трябва да са неотрицателни числа, ако са подадени.
      - price_discount не може да е по-висока от price_regular, ако и двете присъстват.

    Връща dict с грешки — ако е празен, данните са валидни.

    Пример:
        errors = validate_price_history({
            "price_regular": 19.99,
            "price_discount": 14.99,   # незадължително
            "currency": "BGN",         # незадължително
        })
    """
    errors = {}

    # --- currency (незадължително — ако липсва, скрейпърът ползва default) ---
    currency = data.get("currency")
    if currency is not None and not str(currency).strip():
        errors["currency"] = "Field 'currency' is provided but is empty."

    # --- price_regular ---
    price_regular = data.get("price_regular")
    has_regular = price_regular is not None
    if has_regular and not _is_non_negative_number(price_regular):
        errors["price_regular"] = (
            f"'price_regular' must be a non-negative number obtained: '{price_regular}'."
        )

    # --- price_discount ---
    price_discount = data.get("price_discount")
    has_discount = price_discount is not None
    if has_discount and not _is_non_negative_number(price_discount):
        errors["price_discount"] = (
            f"'price_discount' must be a non-negative number obtained: '{price_discount}'."
        )

    # --- поне една цена трябва да присъства ---
    if not has_regular and not has_discount:
        errors["price"] = "At least one of 'price_regular' or 'price_discount' must be provided."

    # --- отстъпката не може да надвишава редовната цена ---
    if (
        has_regular
        and has_discount
        and "price_regular" not in errors
        and "price_discount" not in errors
    ):
        if float(price_discount) > float(price_regular):
            errors["price_discount"] = (
                f"'price_discount' ({price_discount}) cannot be higher "
                f"than 'price_regular' ({price_regular})."
            )

    return errors


# ---------------------------------------------------------------------------
# Удобна обвивка — валидира и двата обекта наведнъж
# ---------------------------------------------------------------------------

def validate_scrape_result(product_data: dict, price_data: dict) -> dict:
    """
    Валидира продукт и цена заедно.

    Връща обединен dict с грешки по секции:
      { "product": {...}, "price_history": {...} }

    Ако резултатът е празен dict — данните са готови за запис в БД.

    Пример за употреба в скрейпър:
        errors = validate_scrape_result(product_data, price_data)
        if errors:
            log.warning("Невалидни данни — пропуснат. Грешки: %s", errors)
            return False
        # ... запис в БД
    """
    result = {}

    product_errors = validate_product(product_data)
    if product_errors:
        result["product"] = product_errors

    price_errors = validate_price_history(price_data)
    if price_errors:
        result["price_history"] = price_errors

    return result


# ---------------------------------------------------------------------------
# Бърз тест при директно стартиране
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    print("=== Тест на validator.py ===\n")

    # --- 1. Валиден случай с намаление ---
    errors = validate_scrape_result(
        product_data={
            "name": "Sony WH-1000XM5",
            "category": "Слушалки",
            "product_url": "https://tmarketonline.bg/product/sony-wh1000xm5",
            "source_site": "tmarket",
        },
        price_data={
            "price_regular": 349.99,
            "price_discount": 299.99,
            "currency": "BGN",
        },
    )
    print("1. Валиден (с намаление):", errors or "✓ Няма грешки")

    # --- 2. Валиден случай само с редовна цена ---
    errors = validate_scrape_result(
        product_data={
            "name": "Мляко 1л",
            "product_url": "https://somesite.bg/product/mlqko",
            "source_site": "somesite",
        },
        price_data={
            "price_regular": 2.49,
        },
    )
    print("2. Валиден (само редовна цена):", errors or "✓ Няма грешки")

    # --- 3. Невалиден случай ---
    errors = validate_scrape_result(
        product_data={
            "name": "",
            "product_url": "не-е-url",
            "source_site": "",
        },
        price_data={
            "price_regular": "абв",
            "price_discount": 500,
            "currency": "",
        },
    )
    print("\n3. Невалиден случай:")
    for section, errs in errors.items():
        print(f"  [{section}]")
        for field, msg in errs.items():
            print(f"    {field}: {msg}")

    # --- 4. Невалиден — discount > regular ---
    errors = validate_scrape_result(
        product_data={
            "name": "Продукт",
            "product_url": "https://example.com/p/1",
            "source_site": "example",
        },
        price_data={
            "price_regular": 10.00,
            "price_discount": 15.00,
        },
    )
    print("\n4. Discount > Regular:")
    for section, errs in errors.items():
        print(f"  [{section}]")
        for field, msg in errs.items():
            print(f"    {field}: {msg}")