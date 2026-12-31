"""Child process for the crash test. Writes shipments, each WITH its outbox row in one transaction, and prints the
number only AFTER the commit returned, so the parent knows what was acknowledged before it killed this process."""
import sys
import uuid

from phase0.encryption import edb

path, key_hex = sys.argv[1], bytes.fromhex(sys.argv[2])
conn = edb.connect(path, key_hex)
conn.execute("CREATE TABLE IF NOT EXISTS shipments (id TEXT PRIMARY KEY, n INTEGER UNIQUE, body TEXT)")
conn.execute("CREATE TABLE IF NOT EXISTS outbox (mutation_id TEXT PRIMARY KEY, n INTEGER UNIQUE)")
conn.commit()
n = (conn.execute("SELECT COALESCE(MAX(n), 0) FROM shipments").fetchone()[0])
while True:
    n += 1
    with conn:  # one transaction: the change and its outbox row
        conn.execute("INSERT INTO shipments VALUES (?, ?, ?)", (str(uuid.uuid4()), n, "x" * 400))
        conn.execute("INSERT INTO outbox VALUES (?, ?)", (str(uuid.uuid4()), n))
    print(n, flush=True)  # acknowledged
