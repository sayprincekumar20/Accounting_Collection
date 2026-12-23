"""Make a named Finance Hub login for one employee (so the audit trail knows who saved a bill).

    python -m app.tools.employee "Maria Santos" maria

Prints a new password (give it to that person only) and the entry for DASHBOARD_EMPLOYEES on the Finance Hub. Only a
hash of the password goes into the settings. Several people: join the entries with a semicolon.
"""

import argparse
import hashlib
import re
import secrets
import string

ROUNDS = 100_000
ROLES = ("purchases", "ar", "admin")


def entry(name: str, login: str, role: str, password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ROUNDS)
    return f"{name}|{login}|{role}|{ROUNDS}.{salt.hex()}.{digest.hex()}"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("name", help='full name, e.g. "Maria Santos"')
    p.add_argument("login", help="short sign-in name, e.g. maria")
    p.add_argument(
        "--role", choices=ROLES, default="purchases", help="what the person may open (default: Purchases)"
    )
    a = p.parse_args(argv)
    name = " ".join(a.name.split())
    if not 2 <= len(name) <= 80 or re.search(r"[|;]", name):
        p.error("the name must be 2 to 80 characters, without | or ;")
    if not re.fullmatch(r"[a-z0-9._-]{2,40}", a.login):
        p.error("the login must be 2 to 40 characters: a-z, 0-9, dot, dash, underscore")
    letters = string.ascii_letters + string.digits
    password = "".join(secrets.choice(letters) for _ in range(16))
    print(f"Password for {name} (shown once): {password}")
    print(f"Entry for DASHBOARD_EMPLOYEES: {entry(name, a.login, a.role, password)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
