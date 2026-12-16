"""Generate deterministic, entirely synthetic RetailIQ source data."""

import csv
import json
import random
import sqlite3
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

SEED = 42
SALES_COUNT = 5_000
CUSTOMER_COUNT = 250
PRODUCT_COUNT = 100
RETURN_COUNT = 500
START_DATE = date(2025, 1, 1)
END_DATE = date(2025, 12, 31)
CENT = Decimal("0.01")

ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data" / "raw"
SALES_CSV = RAW_DIR / "sales.csv"
DATABASE = RAW_DIR / "retail_operations.db"
SUMMARY_JSON = ROOT / "evidence" / "02_data_sources" / "data_generation_summary.json"

SALES_FIELDS = (
    "sale_id",
    "customer_id",
    "product_id",
    "sale_date",
    "quantity",
    "unit_price",
    "gross_amount",
    "payment_method",
)

CATEGORIES = ("Apparel", "Beauty", "Electronics", "Home", "Sports", "Toys")
SEGMENTS = ("Budget", "Standard", "Premium")
CITIES = ("Ashford", "Brookhaven", "Cedar Falls", "Duneshire", "Elm Harbor")
REGIONS = ("Central", "East", "North", "South", "West")
PAYMENT_METHODS = ("Card", "Cash", "Gift Card", "Mobile Pay")
RETURN_REASONS = (
    "Arrived damaged",
    "Incorrect item",
    "Not as expected",
    "No longer needed",
    "Size or fit",
)


def random_date(rng: random.Random, start: date, end: date) -> date:
    """Choose a date in the inclusive interval."""
    return start + timedelta(days=rng.randrange((end - start).days + 1))


def money(value: Decimal) -> str:
    return str(value.quantize(CENT))


def create_customers(rng: random.Random) -> list[dict[str, Any]]:
    customers = []
    for number in range(1, CUSTOMER_COUNT + 1):
        customers.append(
            {
                "customer_id": f"C{number:04d}",
                "customer_segment": rng.choice(SEGMENTS),
                "city": rng.choice(CITIES),
                "region": rng.choice(REGIONS),
                "join_date": random_date(rng, date(2020, 1, 1), END_DATE),
            }
        )
    return customers


def create_products(rng: random.Random) -> list[dict[str, Any]]:
    products = []
    for number in range(1, PRODUCT_COUNT + 1):
        price_cents = rng.randint(500, 50_000)
        cost_cents = rng.randint(1, price_cents - 1)
        category = rng.choice(CATEGORIES)
        products.append(
            {
                "product_id": f"P{number:04d}",
                "product_name": f"Synthetic {category} Item {number:03d}",
                "category": category,
                "unit_price": Decimal(price_cents) / 100,
                "unit_cost": Decimal(cost_cents) / 100,
            }
        )
    return products


def create_sales(
    rng: random.Random,
    customers: list[dict[str, Any]],
    products: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    sales = []
    for number in range(1, SALES_COUNT + 1):
        customer = rng.choice(customers)
        sale_date = random_date(rng, max(START_DATE, customer["join_date"]), END_DATE)
        product = rng.choice(products)
        quantity = rng.randint(1, 10)
        unit_price = product["unit_price"]
        sales.append(
            {
                "sale_id": f"S{number:06d}",
                "customer_id": customer["customer_id"],
                "product_id": product["product_id"],
                "sale_date": sale_date,
                "quantity": quantity,
                "unit_price": unit_price,
                "gross_amount": unit_price * quantity,
                "payment_method": rng.choice(PAYMENT_METHODS),
            }
        )
    return sales


def create_returns(
    rng: random.Random, sales: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    returned_sales = rng.sample(sales, RETURN_COUNT)
    returns = []
    for number, sale in enumerate(returned_sales, start=1):
        return_quantity = rng.randint(1, sale["quantity"])
        returns.append(
            {
                "return_id": f"R{number:04d}",
                "sale_id": sale["sale_id"],
                "return_date": random_date(rng, sale["sale_date"], END_DATE),
                "return_quantity": return_quantity,
                "refund_amount": sale["unit_price"] * return_quantity,
                "return_reason": rng.choice(RETURN_REASONS),
            }
        )
    return returns


def validate_data(
    customers: list[dict[str, Any]],
    products: list[dict[str, Any]],
    sales: list[dict[str, Any]],
    returns: list[dict[str, Any]],
) -> None:
    customer_by_id = {customer["customer_id"]: customer for customer in customers}
    sale_by_id = {sale["sale_id"]: sale for sale in sales}
    product_ids = {product["product_id"] for product in products}

    if len(customer_by_id) != CUSTOMER_COUNT or len(sale_by_id) != SALES_COUNT:
        raise ValueError("Generated customer or sale IDs are not unique.")
    if len({product["product_id"] for product in products}) != PRODUCT_COUNT:
        raise ValueError("Generated product IDs are not unique.")
    if len({record["return_id"] for record in returns}) != RETURN_COUNT:
        raise ValueError("Generated return IDs are not unique.")

    for product in products:
        if product["unit_cost"] >= product["unit_price"]:
            raise ValueError(f"Product {product['product_id']} cost is not below price.")

    for sale in sales:
        customer = customer_by_id.get(sale["customer_id"])
        if customer is None or sale["product_id"] not in product_ids:
            raise ValueError(f"Sale {sale['sale_id']} has an invalid foreign key.")
        if not (START_DATE <= sale["sale_date"] <= END_DATE):
            raise ValueError(f"Sale {sale['sale_id']} is outside 2025.")
        if sale["sale_date"] < customer["join_date"]:
            raise ValueError(f"Sale {sale['sale_id']} predates customer join date.")
        if sale["quantity"] <= 0 or sale["gross_amount"] != sale["unit_price"] * sale["quantity"]:
            raise ValueError(f"Sale {sale['sale_id']} has invalid quantity or amount.")

    seen_sale_ids = set()
    for record in returns:
        sale = sale_by_id.get(record["sale_id"])
        if sale is None or record["sale_id"] in seen_sale_ids:
            raise ValueError("A return has an invalid or duplicate sale reference.")
        seen_sale_ids.add(record["sale_id"])
        if record["return_date"] < sale["sale_date"]:
            raise ValueError(f"Return {record['return_id']} predates its sale.")
        if not (0 < record["return_quantity"] <= sale["quantity"]):
            raise ValueError(f"Return {record['return_id']} has an invalid quantity.")
        if record["refund_amount"] != sale["unit_price"] * record["return_quantity"]:
            raise ValueError(f"Return {record['return_id']} has an invalid refund.")
    if len(seen_sale_ids) != RETURN_COUNT:
        raise ValueError("Returns do not reference 500 distinct sales.")


def write_sales_csv(sales: list[dict[str, Any]]) -> None:
    with SALES_CSV.open("w", newline="", encoding="utf-8") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=SALES_FIELDS)
        writer.writeheader()
        for sale in sales:
            writer.writerow(
                {
                    **sale,
                    "sale_date": sale["sale_date"].isoformat(),
                    "unit_price": money(sale["unit_price"]),
                    "gross_amount": money(sale["gross_amount"]),
                }
            )


def write_database(
    customers: list[dict[str, Any]],
    products: list[dict[str, Any]],
    sales: list[dict[str, Any]],
    returns: list[dict[str, Any]],
) -> None:
    with sqlite3.connect(DATABASE) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS customers (
                customer_id TEXT PRIMARY KEY,
                customer_segment TEXT NOT NULL,
                city TEXT NOT NULL,
                region TEXT NOT NULL,
                join_date TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS products (
                product_id TEXT PRIMARY KEY,
                product_name TEXT NOT NULL,
                category TEXT NOT NULL,
                unit_price TEXT NOT NULL,
                unit_cost TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS sales (
                sale_id TEXT PRIMARY KEY,
                customer_id TEXT NOT NULL REFERENCES customers(customer_id),
                product_id TEXT NOT NULL REFERENCES products(product_id),
                sale_date TEXT NOT NULL,
                quantity INTEGER NOT NULL CHECK (quantity > 0),
                unit_price TEXT NOT NULL,
                gross_amount TEXT NOT NULL,
                payment_method TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS returns (
                return_id TEXT PRIMARY KEY,
                sale_id TEXT NOT NULL UNIQUE REFERENCES sales(sale_id),
                return_date TEXT NOT NULL,
                return_quantity INTEGER NOT NULL CHECK (return_quantity > 0),
                refund_amount TEXT NOT NULL,
                return_reason TEXT NOT NULL
            );
            CREATE TRIGGER IF NOT EXISTS validate_return_insert
            BEFORE INSERT ON returns
            WHEN NEW.return_quantity > (
                SELECT quantity FROM sales WHERE sale_id = NEW.sale_id
            ) OR NEW.return_date < (
                SELECT sale_date FROM sales WHERE sale_id = NEW.sale_id
            )
            BEGIN
                SELECT RAISE(ABORT, 'return quantity or date is invalid');
            END;
            """
        )
        connection.execute("DELETE FROM returns")
        connection.execute("DELETE FROM sales")
        connection.execute("DELETE FROM customers")
        connection.execute("DELETE FROM products")
        connection.executemany(
            "INSERT INTO customers VALUES (?, ?, ?, ?, ?)",
            [
                (
                    customer["customer_id"],
                    customer["customer_segment"],
                    customer["city"],
                    customer["region"],
                    customer["join_date"].isoformat(),
                )
                for customer in customers
            ],
        )
        connection.executemany(
            "INSERT INTO products VALUES (?, ?, ?, ?, ?)",
            [
                (
                    product["product_id"],
                    product["product_name"],
                    product["category"],
                    money(product["unit_price"]),
                    money(product["unit_cost"]),
                )
                for product in products
            ],
        )
        connection.executemany(
            "INSERT INTO sales VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    sale["sale_id"],
                    sale["customer_id"],
                    sale["product_id"],
                    sale["sale_date"].isoformat(),
                    sale["quantity"],
                    money(sale["unit_price"]),
                    money(sale["gross_amount"]),
                    sale["payment_method"],
                )
                for sale in sales
            ],
        )
        connection.executemany(
            "INSERT INTO returns VALUES (?, ?, ?, ?, ?, ?)",
            [
                (
                    record["return_id"],
                    record["sale_id"],
                    record["return_date"].isoformat(),
                    record["return_quantity"],
                    money(record["refund_amount"]),
                    record["return_reason"],
                )
                for record in returns
            ],
        )


def write_summary(
    customers: list[dict[str, Any]],
    products: list[dict[str, Any]],
    sales: list[dict[str, Any]],
    returns: list[dict[str, Any]],
) -> dict[str, Any]:
    gross_revenue = sum((sale["gross_amount"] for sale in sales), Decimal("0.00"))
    total_refunds = sum((record["refund_amount"] for record in returns), Decimal("0.00"))
    summary = {
        "seed": SEED,
        "record_counts": {
            "sales": len(sales),
            "customers": len(customers),
            "products": len(products),
            "returns": len(returns),
        },
        "gross_revenue": money(gross_revenue),
        "total_refunds": money(total_refunds),
        "net_revenue": money(gross_revenue - total_refunds),
    }
    with SUMMARY_JSON.open("w", encoding="utf-8") as json_file:
        json.dump(summary, json_file, indent=2)
        json_file.write("\n")
    return summary


def main() -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    SUMMARY_JSON.parent.mkdir(parents=True, exist_ok=True)

    rng = random.Random(SEED)
    customers = create_customers(rng)
    products = create_products(rng)
    sales = create_sales(rng, customers, products)
    returns = create_returns(rng, sales)
    validate_data(customers, products, sales, returns)

    write_sales_csv(sales)
    write_database(customers, products, sales, returns)
    summary = write_summary(customers, products, sales, returns)

    print(
        "Record counts: "
        f"sales={len(sales)}, customers={len(customers)}, "
        f"products={len(products)}, returns={len(returns)}"
    )
    print(f"Gross revenue: {summary['gross_revenue']}")
    print(f"Total refunds: {summary['total_refunds']}")
    print(f"Net revenue: {summary['net_revenue']}")


if __name__ == "__main__":
    main()
