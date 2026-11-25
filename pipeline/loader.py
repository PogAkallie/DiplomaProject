
import sqlite3
import logging
from datetime import datetime, timezone


log = logging.getLogger(__name__)

# Запис на продукт

def get_or_create_product(
    cursor: sqlite3.Cursor,
    name: str,
    category: str | None,
    product_url: str,
    source_site: str,
) -> int:

#Връща id на продукта ако вече съществува, иначе го създава.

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


# Запис на ценова история

def insert_price_history(
    cursor: sqlite3.Cursor,
    product_id: int,
    price_regular: float | None,
    price_discount: float | None,
    currency: str = "EUR",
    extraction_level: str = "dom",
) -> None:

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
        # Уникалният индекс е отхвърлил записа - вече има цена за днес.
        # log.info за да го имаме описано.
        log.info("Price already recorded today for product_id=%d — skipped.", product_id)
        return

    log.debug(
        "Price saved: product_id=%d, regular=%s, discount=%s, currency=%s, level=%s",
        product_id, price_regular, price_discount, currency, extraction_level,
    )


# Главна функция за запис

def save_product_with_price(
    cursor: sqlite3.Cursor,
    product_data: dict,
    price_data: dict,
    extraction_level: str = "dom",
) -> int:
  
    #Записва продукт и цена в БД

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