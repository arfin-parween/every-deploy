"""Rule: every unit that left stock belongs to an order."""
import sqlite3
import sys

con = sqlite3.connect(sys.argv[1] if len(sys.argv) > 1 else "shop.db")
units, = con.execute("SELECT units FROM stock WHERE sku = 'LAMP'").fetchone()
ordered, = con.execute("SELECT coalesce(sum(qty), 0) FROM orders WHERE sku = 'LAMP'").fetchone()
gone = 100000 - units
if gone != ordered:
    print("%d units left stock, %d are in orders: %d units reserved by orders that were never written"
          % (gone, ordered, gone - ordered))
    sys.exit(1)
print("%d units sold, all in orders" % ordered)
