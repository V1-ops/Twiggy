"""Seed the restaurant and dish catalogue from the supplied JSON dataset."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from sqlalchemy import delete, func, select

from backend.db import SessionLocal
from backend.models import Dish, Restaurant

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "twiggy_genie_v1"


def load_json(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as handle:
        records = json.load(handle)
    if not isinstance(records, list):
        raise ValueError(f"Expected a JSON array in {path}")
    return records


def seed(*, replace: bool = False) -> None:
    restaurants_data = load_json(DATA_DIR / "restaurants.json")
    dishes_data = load_json(DATA_DIR / "dishes.json")

    restaurant_ids = {row["id"] for row in restaurants_data}
    dish_ids = [row["id"] for row in dishes_data]
    if len(restaurants_data) != 120 or len(restaurant_ids) != 120:
        raise ValueError("Dataset must contain 120 unique restaurants")
    if len(dishes_data) != 3000 or len(set(dish_ids)) != 3000:
        raise ValueError("Dataset must contain 3,000 unique dishes")

    counts = Counter(row["restaurant_id"] for row in dishes_data)
    if set(counts) != restaurant_ids or set(counts.values()) != {25}:
        raise ValueError("Every restaurant must have exactly 25 dishes")
    if any(row["restaurant_id"] not in restaurant_ids for row in dishes_data):
        raise ValueError("Every dish must reference an existing restaurant")

    restaurants = [
        Restaurant(
            id=row["id"], name=row["name"], city=row["city"], cuisine=row["cuisine"],
            description=row["description"], latitude=row["lat"], longitude=row["lng"],
            rating=row["rating"], open_hours=row["open_hours"], is_open=row["is_open"],
            price_band=row["price_band"],
        )
        for row in restaurants_data
    ]
    dishes = [
        Dish(
            id=row["id"], restaurant_id=row["restaurant_id"], name=row["name"],
            veg_type=row["veg_type"], jain_friendly=row["jain_friendly"],
            spice_level=row["spice_level"],
            allergens=sorted({str(value).strip().lower() for value in row.get("allergens", []) if str(value).strip()}),
            price_paise=int(row["price"]) * 100, prep_minutes=row["prep_minutes"],
            rating=row["rating"], available=True,
        )
        for row in dishes_data
    ]

    with SessionLocal.begin() as db:
        existing = db.scalar(select(func.count()).select_from(Restaurant))
        if existing and not replace:
            raise RuntimeError("Catalogue is already seeded; rerun with --replace to replace it")
        if replace:
            db.execute(delete(Dish))
            db.execute(delete(Restaurant))
        db.add_all(restaurants)
        db.add_all(dishes)

    with SessionLocal() as db:
        restaurant_count = db.scalar(select(func.count()).select_from(Restaurant))
        dish_count = db.scalar(select(func.count()).select_from(Dish))
        if restaurant_count != 120 or dish_count != 3000:
            raise RuntimeError(f"Seed verification failed: {restaurant_count} restaurants, {dish_count} dishes")
        print(f"Seeded and verified {restaurant_count} restaurants and {dish_count} dishes.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replace", action="store_true", help="Replace existing catalogue rows")
    seed(replace=parser.parse_args().replace)
