"""
loader.py
Отговаря за всички операции с БД — създаване на таблици, четене и запис.

Ред на pipeline-а:
    scraper  →  cleaner  →  validator  →  loader  →  БД

Получава само вече почистени и валидирани данни.
Никога не почиства, не валидира и не трансформира данни сам.
"""

import sqlite3
import logging
from datetime import datetime, timezone


log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Запис на продукт
# ---------------------------------------------------------------------------

def get_or_create_product(
    cursor: sqlite3.Cursor,
    name: str,
    category: str | None,
    product_url: str,
    source_site: str,
) -> int:
    """
    Връща id на продукта ако вече съществува, иначе го създава.

    Очаква почистени и валидирани стойности.
    """
    cursor.execute(
        "SELECT id, name, category FROM products WHERE product_url = ? AND source_site = ?",
        (product_url, source_site),
    )
    row = cursor.fetchone()
    if row:
        existing_id, existing_name, existing_category = row
        if existing_name != name or existing_category != category:
            cursor.execute(
                "UPDATE products SET name = ?, category = ? WHERE id = ?",
                (name, category, existing_id),
            )
            log.debug("Updated product #%d: '%s' → '%s'", existing_id, existing_name, name)
        return existing_id

    cursor.execute(
        "INSERT INTO products (name, category, product_url, source_site) VALUES (?, ?, ?, ?)",
        (name, category, product_url, source_site),
    )
    log.debug("New product: '%s' (%s)", name, source_site)
    return cursor.lastrowid


# ---------------------------------------------------------------------------
# Запис на ценова история
# ---------------------------------------------------------------------------

def insert_price_history(
    cursor: sqlite3.Cursor,
    product_id: int,
    price_regular: float | None,
    price_discount: float | None,
    currency: str = "EUR",
    extraction_level: str = "dom",
) -> None:
    """
    Добавя запис в price_history.

    scraped_at се генерира тук — в UTC — за да е консистентно
    независимо от часовата зона на машината.

    extraction_level пази произхода на записа ('json' / 'dom' /
    'heuristic'), за да може анализът да третира отделно данни от
    по-ненадеждни нива на извличане.

    Ако вече има запис за същия продукт на същата дата — пропуска се,
    за да се избегнат дубликати при повторно пускане. Дедупликацията
    се налага от уникалния индекс idx_price_unique_day в схемата
    (product_id + календарен ден); INSERT OR IGNORE я задейства с една
    заявка вместо отделни SELECT и INSERT.
    """
    scraped_at = datetime.now(timezone.utc).isoformat()

    cursor.execute(
        """
        INSERT OR IGNORE INTO price_history
            (product_id, price_regular, price_discount, currency,
             extraction_level, scraped_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (product_id, price_regular, price_discount, currency,
         extraction_level, scraped_at),
    )

    if cursor.rowcount == 0:
        # Уникалният индекс е отхвърлил записа — вече има цена за днес.
        # log.info за да е видимо при ръчно повторно стартиране в същия ден.
        log.info("Price already recorded today for product_id=%d — skipped.", product_id)
        return

    log.debug(
        "Price saved: product_id=%d, regular=%s, discount=%s, currency=%s, level=%s",
        product_id, price_regular, price_discount, currency, extraction_level,
    )


# ---------------------------------------------------------------------------
# Главна функция за запис — използва се от скрейпърите
# ---------------------------------------------------------------------------

def save_product_with_price(
    cursor: sqlite3.Cursor,
    product_data: dict,
    price_data: dict,
    extraction_level: str = "dom",
) -> int:
    """
    Записва продукт и цена в БД в една операция.

    Очаква вече почистени и валидирани dicts:
      product_data: {"name", "category", "product_url", "source_site"}
      price_data:   {"price_regular", "price_discount", "currency"}

    extraction_level отбелязва от кое ниво на извличане идва записът
    ('json' / 'dom' / 'heuristic') — data provenance за анализа.

    Връща product_id.

    Пример за употреба в скрейпър:
        product_id = save_product_with_price(
            cursor, product_data, price_data, extraction_level="dom"
        )
    """
    product_id = get_or_create_product(
        cursor,
        name        = product_data["name"],
        category    = product_data.get("category"),
        product_url = product_data["product_url"],
        source_site = product_data["source_site"],
    )

    insert_price_history(
        cursor,
        product_id       = product_id,
        price_regular    = price_data.get("price_regular"),
        price_discount   = price_data.get("price_discount"),
        currency         = price_data.get("currency") or "EUR",
        extraction_level = extraction_level,
    )

    return product_id