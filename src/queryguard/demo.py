"""Deterministic ecommerce demonstration database."""
from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path


def create_demo(path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as db:
        db.executescript("""
        DROP TABLE IF EXISTS order_items;
        DROP TABLE IF EXISTS orders;
        DROP TABLE IF EXISTS products;
        DROP TABLE IF EXISTS customers;
        CREATE TABLE customers(id INTEGER PRIMARY KEY, name TEXT, region TEXT, phone TEXT, email TEXT);
        CREATE TABLE products(id INTEGER PRIMARY KEY, name TEXT, category TEXT, price REAL);
        CREATE TABLE orders(id INTEGER PRIMARY KEY, customer_id INTEGER REFERENCES customers(id), order_date TEXT, status TEXT);
        CREATE TABLE order_items(id INTEGER PRIMARY KEY, order_id INTEGER REFERENCES orders(id), product_id INTEGER REFERENCES products(id), quantity INTEGER, unit_price REAL);
        INSERT INTO customers VALUES
          (1,'陈晨','华东','13800000001','chen@example.test'),
          (2,'李明','华南','13800000002','li@example.test'),
          (3,'王雪','华东','13800000003','wang@example.test'),
          (4,'赵华','华北','13800000004','zhao@example.test');
        INSERT INTO products VALUES
          (1,'键盘','数码',199),(2,'耳机','数码',299),(3,'笔记本','文具',25);
        INSERT INTO orders VALUES
          (1,1,'2026-01-05','paid'),(2,2,'2026-01-08','paid'),
          (3,1,'2026-02-02','paid'),(4,3,'2026-02-10','cancelled'),
          (5,4,'2026-02-12','paid');
        INSERT INTO order_items VALUES
          (1,1,1,2,199),(2,1,3,3,25),(3,2,2,1,299),
          (4,3,2,2,299),(5,4,1,1,199),(6,5,3,4,25);
        """)
    return path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--path", default="data/demo.sqlite")
    args = parser.parse_args()
    print(create_demo(args.path))


if __name__ == "__main__":
    main()
