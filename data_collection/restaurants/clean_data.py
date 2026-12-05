import os; os.chdir(os.path.dirname(os.path.abspath(__file__)))   # relative files (restaurants.db, jaipur.html) live next to this script
import re
import sqlite3

conn = sqlite3.connect("restaurants.db")
rows = conn.execute("SELECT id, address, description FROM restaurants").fetchall()

for rid, address, desc in rows:
    new_desc = re.sub(r"'{2,}", "", desc) if desc else desc       # remove ''' and ''
    new_addr = address.strip().rstrip(",").strip() if address else address
    if (new_desc, new_addr) != (desc, address):
        conn.execute("UPDATE restaurants SET address=?, description=? WHERE id=?",
                     (new_addr, new_desc, rid))

conn.commit()
print("done")
conn.close()