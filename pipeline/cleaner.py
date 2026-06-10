"""
cleaner.py
Нормализира скрейпнати данни преди валидация и запис в БД.

Ред на pipeline-а:
    scraper  →  cleaner  →  validator  →  loader  →  БД

Правила:
  - Премахва излишни интервали от текстови полета.
  - Нормализира цени от всякакъв формат към float  (1 999,99 → 1999.99).
  - Стандартизира валутата към код с главни букви     (bgn → BGN, лв → BGN, € → EUR).
  - Никога не хвърля изключение — при невъзможност връща None за съответното поле.
"""

import re

# ---------------------------------------------------------------------------
# Таблица за разпознаване на валута
# ---------------------------------------------------------------------------

_CURRENCY_MAP = {
    # BGN
    "bgn": "BGN", "лв": "BGN", "lv": "BGN", "лева": "BGN",
    # EUR
    "eur": "EUR", "€": "EUR", "euro": "EUR", "евро": "EUR",
    # USD
    "usd": "USD", "$": "USD", "долар": "USD",
    # GBP
    "gbp": "GBP", "£": "GBP",
}

# Regex: засича число от вида 1 999,99 / 1.999,99 / 1,999.99 / 1999.99 / 1,99
#
# Две алтернативи (втората е важна — без нея числа без хиляден разделител
# над 999 се отрязват, напр. "1999.99" → "199"):
#   1) Цифри с хиляден разделител (точка/запетая/интервал) — поне 1 група
#   2) Обикновени цифри + опционална десетична част
_PRICE_RE = re.compile(
    r"""
    (\d{1,3}(?:[\s.,]\d{3})+(?:[.,]\d{1,2})?    # с хиляден разделител (1+ групи)
    |\d+(?:[.,]\d{1,2})?)                        # ИЛИ обикновени цифри + опц. десетична
    """,
    re.VERBOSE,
)


# ---------------------------------------------------------------------------
# Помощни функции
# ---------------------------------------------------------------------------

def _clean_str(value) -> str | None:
    """Премахва водещи/следващи интервали и колапсира вътрешните."""
    if value is None:
        return None
    cleaned = re.sub(r"\s+", " ", str(value)).strip()
    return cleaned if cleaned else None


def _normalize_price(value) -> float | None:
    """
    Нормализира цена от произволен формат към float.

    Поддържа:
      "1 999,99"  → 1999.99
      "1.999,99"  → 1999.99
      "1,999.99"  → 1999.99
      "1999.99"   → 1999.99
      "1,99"      → 1.99
      19.99       → 19.99  (вече float/int)
    """
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)

    text = str(value).strip()

    # Намираме числото в текста (игнорираме валутни символи и суфикси)
    match = _PRICE_RE.search(text)
    if not match:
        return None

    raw = match.group(1)

    # Определяме дали запетаята е хиляден разделител или десетичен
    has_dot   = "." in raw
    has_comma = "," in raw

    if has_dot and has_comma:
        # Кой е последен — той е десетичният
        if raw.rfind(".") > raw.rfind(","):
            # формат: 1,999.99
            raw = raw.replace(",", "")
        else:
            # формат: 1.999,99
            raw = raw.replace(".", "").replace(",", ".")
    elif has_comma:
        # Само запетая: може да е 1,99 (десетична) или 1,999 (хилядна)
        parts = raw.split(",")
        if len(parts) == 2 and len(parts[1]) <= 2:
            raw = raw.replace(",", ".")   # десетична: 1,99 → 1.99
        else:
            raw = raw.replace(",", "")    # хилядна:   1,999 → 1999
    elif has_dot:
        # Само точка: може да е 1.99 (десетична) или 1.999 (хилядна)
        parts = raw.split(".")
        if len(parts) == 2 and len(parts[1]) <= 2:
            pass                          # вече коректна десетична: 1.99
        else:
            raw = raw.replace(".", "")    # хилядна: 1.999 → 1999

    raw = raw.replace(" ", "")  # премахва хиляден интервал: "1 999.99" → "1999.99"
    try:
        return float(raw)
    except ValueError:
        return None


def _normalize_currency(value) -> str | None:
    """
    Нормализира валутния символ/код към стандартен ISO код.

    "bgn" → "BGN", "лв" → "BGN", "€" → "EUR", None → None
    """
    if value is None:
        return None
    # rstrip(".") премахва крайни точки ("лв." → "лв", "ЛВ." → "лв"),
    # иначе ключът не съвпада с таблицата и валутата остава неразпозната.
    key = str(value).strip().lower().rstrip(".")
    return _CURRENCY_MAP.get(key, str(value).strip().upper() or None)


# ---------------------------------------------------------------------------
# Публични функции
# ---------------------------------------------------------------------------

def clean_product(data: dict) -> dict:
    """
    Нормализира dict с данни за продукт.

    Входни полета:  name, category, product_url, source_site
    Изходни полета: същите, нормализирани

    Пример:
        clean_product({
            "name": "  Мляко   3.6%  ",
            "category": "  Млечни продукти  ",
            "product_url": "https://example.com/p/1",
            "source_site": "example",
        })
        # → {"name": "Мляко 3.6%", "category": "Млечни продукти", ...}
    """
    return {
        "name":        _clean_str(data.get("name")),
        "category":    _clean_str(data.get("category")),
        "product_url": _clean_str(data.get("product_url")),
        "source_site": _clean_str(data.get("source_site")),
    }


def clean_price(data: dict) -> dict:
    """
    Нормализира dict с ценови данни.

    Входни полета:  price_regular, price_discount, currency
    Изходни полета: същите, нормализирани

    Пример:
        clean_price({
            "price_regular":  "1 999,99 лв",
            "price_discount": "1.499,00",
            "currency": "лв",
        })
        # → {"price_regular": 1999.99, "price_discount": 1499.0, "currency": "BGN"}
    """
    return {
        "price_regular":  _normalize_price(data.get("price_regular")),
        "price_discount": _normalize_price(data.get("price_discount")),
        "currency":       _normalize_currency(data.get("currency")),
    }


# ---------------------------------------------------------------------------
# Бърз тест при директно стартиране
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    print("=== Тест на cleaner.py ===\n")

    # --- Продукти ---
    cases = [
        {"name": "  Мляко   3.6%  ", "category": "  Млечни  ", "product_url": "https://x.bg/p/1", "source_site": " tmarket "},
        {"name": None, "category": "", "product_url": "https://x.bg/p/2", "source_site": "tmarket"},
    ]
    for c in cases:
        print("product in :", c)
        print("product out:", clean_product(c))
        print()

    # --- Цени ---
    price_cases = [
        {"price_regular": "1 999,99 лв",  "price_discount": None,       "currency": "лв"},
        {"price_regular": "1.999,99",      "price_discount": "1.499,00", "currency": "bgn"},
        {"price_regular": "19.99",         "price_discount": "14.99",    "currency": "€"},
        {"price_regular": "1,99",          "price_discount": None,       "currency": "EUR"},
        {"price_regular": 2.49,            "price_discount": None,       "currency": None},
        {"price_regular": "не-е-цена",     "price_discount": None,       "currency": "BGN"},
    ]
    for c in price_cases:
        print("price in :", c)
        print("price out:", clean_price(c))
        print()