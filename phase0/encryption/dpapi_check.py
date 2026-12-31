"""Windows only. Proves the database key is bound to ONE Windows user on ONE PC.

    python -m phase0.encryption.dpapi_check create       (as the normal user: makes an encrypted database and a protected key)
    python -m phase0.encryption.dpapi_check open         (same user, run it again: must say OPENED; run it after a reboot too)
    python -m phase0.encryption.dpapi_check open         (a DIFFERENT Windows user, same folder: must say REFUSED)

Use the folder C:\\Users\\Public\\labuuh_dpapi_test so that both users can reach the files.
"""
import os
import sys
from pathlib import Path

from phase0.encryption import edb, keystore

FOLDER = Path(os.environ.get("LABUUH_DPAPI_FOLDER", r"C:\Users\Public\labuuh_dpapi_test"))


def main() -> int:
    print(f"Key protection backend: {keystore.BACKEND}")
    if keystore.BACKEND != "windows-dpapi":
        print("This must be run on Windows. The Mac uses a stand-in that proves nothing about Windows.")
        return 2
    FOLDER.mkdir(parents=True, exist_ok=True)
    key_file, db_file = FOLDER / "key.bin", FOLDER / "cargo.db"
    if sys.argv[1:] == ["create"]:
        key = keystore.new_key()
        key_file.write_bytes(keystore.protect(key))
        conn = edb.connect(db_file, key)
        conn.execute("CREATE TABLE IF NOT EXISTS customers (name TEXT)")
        conn.execute("INSERT INTO customers VALUES ('Amina Hassan')")
        conn.commit()
        conn.close()
        print(f"CREATED in {FOLDER}. The key file holds only the Windows-protected key (it is not the key itself).")
        return 0
    if sys.argv[1:] == ["open"]:
        try:
            key = keystore.unprotect(key_file.read_bytes())
        except OSError as error:
            print(f"REFUSED: Windows will not give this user the key ({error}).")
            return 1
        rows = edb.connect(db_file, key).execute("SELECT name FROM customers").fetchall()
        print(f"OPENED: {rows}")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
