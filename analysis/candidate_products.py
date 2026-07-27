"""
candidate_products.py
Помощна справка: кандидати за представителни основни стоки за
хронологичните графики, извлечени от РЕАЛНАТА база данни.

За всяка от търсените групи основни храни (хляб, прясно мляко, яйца,
олио, кафе, захар, брашно, сирене, масло, ориз) скриптът намира
продуктите, чието наименование съдържа ключовата дума, изчислява
дела на присъствие на всеки спрямо седмичния календар на НЕГОВАТА
платформа и отпечатва най-добрите кандидати по източник.

Изборът на конкретните продукти за фигурите се прави на ръка от този
списък: висок дял на присъствие (плътен ред) е по-важен от точното
съвпадение на наименованието.

Стартиране от корена на проекта (изисква реалната products.db):
    python analysis/candidate_products.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from analysis import data_access, transform


# Ключови думи за основни стоки: с малки букви, търсенето е
# нечувствително към регистъра. Умишлено кратки, за да уловят
# вариантите ("Прясно мляко 3,6%", "Мляко прясно UHT" и т.н.).
KEYWORDS = ["хляб", "мляко", "яйца", "олио", "кафе",
            "захар", "брашно", "сирене", "масло", "ориз"]

# Колко кандидата да се показват на ключова дума за източник
TOP_N = 5


def main() -> int:
    for source in ["tmarket", "lidl", "ebag"]:
        obs = data_access.load_price_observations(sources=[source])
        if obs.empty:
            print(f"\n### {source}: няма наблюдения")
            continue

        weekly = transform.weekly_regular_prices(obs)
        matrix = transform.weekly_price_matrix(weekly)
        coverage = transform.product_coverage(matrix)
        meta = transform.product_metadata(obs)

        total_weeks = matrix.shape[0]
        print(f"\n{'=' * 72}")
        print(f"### {source} — {total_weeks} седмици, "
              f"{matrix.shape[1]} продукта в матрицата")
        print(f"{'=' * 72}")

        for kw in KEYWORDS:
            hits = meta[meta["name"].str.lower()
                            .str.contains(kw, na=False)].copy()
            if hits.empty:
                print(f"\n--- '{kw}': няма съвпадения")
                continue
            hits["coverage"] = coverage.reindex(hits.index).fillna(0.0)
            hits = hits.sort_values("coverage", ascending=False).head(TOP_N)

            print(f"\n--- '{kw}' (най-добрите {len(hits)} по присъствие):")
            for pid, row in hits.iterrows():
                weeks_present = int(round(row["coverage"] * total_weeks))
                print(f"    id={pid:<6} присъствие {row['coverage']:.0%} "
                      f"({weeks_present}/{total_weeks} седм.)  "
                      f"[{row['category']}]  {row['name']}")
    return 0


if __name__ == "__main__":
    import logging
    logging.basicConfig(level=logging.WARNING)
    sys.exit(main())