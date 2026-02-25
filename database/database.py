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
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS price_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        product_id INTEGER NOT NULL,
        price_regular REAL,
        price_discount REAL,
        currency TEXT NOT NULL DEFAULT 'EUR',
        scraped_at TEXT NOT NULL,
        FOREIGN KEY(product_id) REFERENCES products(id) ON DELETE CASCADE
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

    conn.commit()
    conn.close()


if __name__ == "__main__":
    create_tables()
    print("Database created successfully with time-series structure.")