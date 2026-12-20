"""Reset shop.db: 100,000 lamps in stock, no orders.  python3 seed.py [db]"""
import sqlite3
import sys

con = sqlite3.connect(sys.argv[1] if len(sys.argv) > 1 else "shop.db")
con.executescript("""
DROP TABLE IF EXISTS stock; DROP TABLE IF EXISTS orders;
CREATE TABLE stock (sku TEXT PRIMARY KEY, units INTEGER NOT NULL);
CREATE TABLE orders (id INTEGER PRIMARY KEY, sku TEXT NOT NULL, qty INTEGER NOT NULL, user TEXT NOT NULL,
                     status TEXT NOT NULL DEFAULT 'paid');
INSERT INTO stock VALUES ('LAMP', 100000);
""")
con.commit()
con.close()
