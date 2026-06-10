import sqlite3

from pathlib import Path

# products.db се създава в root-а на проекта, независимо откъде се стартира
DB_NAME = str(Path(__file__).resolve().parent.parent / "products.db")


def get_connection():
    conn = sqlite3.connect(DB_NAME)
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def create_tables():
    conn = get_connection()
    cursor = conn.cursor()

    # Таблица с уникални продукти
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS products (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        category TEXT,
        product_url TEXT NOT NULL,
        source_site TEXT NOT NULL,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(product_url, source_site)
    );
    """)

    # Таблица с ценова история
    # extraction_level пази произхода на записа (data provenance):
    #   tmarket: 'dom' / 'heuristic';  lidl: 'json' / 'dom'
    # Позволява анализът да изключи или претегли отделно записи от
    # по-ненадеждни нива на извличане.
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS price_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        product_id INTEGER NOT NULL,
        price_regular REAL,
        price_discount REAL,
        currency TEXT NOT NULL DEFAULT 'EUR',
        extraction_level TEXT NOT NULL DEFAULT 'dom',
        scraped_at TEXT NOT NULL,
        FOREIGN KEY(product_id) REFERENCES products(id) ON DELETE CASCADE
    );
    """)

    # --- Миграция за вече съществуваща база без extraction_level ---
    # CREATE TABLE IF NOT EXISTS не променя стара таблица, затова
    # проверяваме колоните и добавяме липсващата с ALTER TABLE.
    cursor.execute("PRAGMA table_info(price_history);")
    columns = {row[1] for row in cursor.fetchall()}
    if "extraction_level" not in columns:
        cursor.execute("""
            ALTER TABLE price_history
            ADD COLUMN extraction_level TEXT NOT NULL DEFAULT 'dom';
        """)
        # Натрупаните Lidl записи са дошли от JSON нивото (heuristic
        # никога не е сработвало) — коригираме ги еднократно.
        cursor.execute("""
            UPDATE price_history
            SET extraction_level = 'json'
            WHERE product_id IN (
                SELECT id FROM products WHERE source_site = 'lidl'
            );
        """)

    # Индекси за по-бързи анализи
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_products_site
        ON products(source_site);
    """)

    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_price_history_product
        ON price_history(product_id);
    """)

    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_price_history_scraped_at
        ON price_history(scraped_at);
    """)

    # --- Уникален индекс: един ценови запис на продукт на календарен ден ---
    # Превръща дедупликацията от кодова проверка в гаранция на ниво схема:
    # базата физически отказва втори запис за същия продукт в същия ден,
    # независимо откъде идва INSERT-ът. loader.py разчита на него
    # чрез INSERT OR IGNORE.
    cursor.execute("""
        SELECT 1 FROM sqlite_master
        WHERE type = 'index' AND name = 'idx_price_unique_day';
    """)
    if not cursor.fetchone():
        # Еднократно защитно почистване: CREATE UNIQUE INDEX се проваля,
        # ако съществуващите данни нарушават уникалността. Пази се
        # най-ранният запис за деня. При чиста база не трие нищо.
        cursor.execute("""
            DELETE FROM price_history
            WHERE id NOT IN (
                SELECT MIN(id)
                FROM price_history
                GROUP BY product_id, date(scraped_at)
            );
        """)
        cursor.execute("""
            CREATE UNIQUE INDEX idx_price_unique_day
            ON price_history(product_id, date(scraped_at));
        """)

    conn.commit()
    conn.close()


if __name__ == "__main__":
    create_tables()
    print("Database created successfully with time-series structure.")