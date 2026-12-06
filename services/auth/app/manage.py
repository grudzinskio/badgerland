"""Admin command line for the auth service.

    docker compose exec auth python -m app.manage promote you@example.com
    docker compose exec auth python -m app.manage demote you@example.com
    docker compose exec auth python -m app.manage list
    docker compose exec -it auth python -m app.manage create-admin admin     # asks for a password
    echo 'pw' | docker compose exec -T auth python -m app.manage create-admin admin --password-stdin

`promote` makes an existing account an admin; `create-admin` creates (or resets) an
admin account whose login can be a plain username such as "admin". The new role is
in tokens issued from the next login.
"""

import getpass
import os
import sys

import psycopg
from argon2 import PasswordHasher


def set_role(conn: psycopg.Connection, email: str, role: str) -> bool:
    cur = conn.execute("UPDATE auth.users SET role = %s WHERE lower(email) = lower(%s)", (role, email))
    return cur.rowcount == 1


def create_admin(conn: psycopg.Connection, login: str, password: str) -> str:
    """Create the admin account, or reset its password and make it admin. Returns 'created' or 'updated'."""
    password_hash = PasswordHasher().hash(password)
    cur = conn.execute(
        "UPDATE auth.users SET password_hash = %s, role = 'admin' WHERE lower(email) = lower(%s)",
        (password_hash, login),
    )
    if cur.rowcount:
        return "updated"
    conn.execute(
        "INSERT INTO auth.users (email, password_hash, role) VALUES (%s, %s, 'admin')", (login, password_hash)
    )
    return "created"


def read_password(from_stdin: bool) -> str:
    if from_stdin:
        return sys.stdin.readline().rstrip("\r\n")
    first = getpass.getpass("Password: ")
    if first != getpass.getpass("Again: "):
        raise SystemExit("Passwords don't match")
    return first


def main(argv: list[str]) -> int:
    if argv[:1] == ["create-admin"] and len(argv) in (2, 3) and argv[2:] in ([], ["--password-stdin"]):
        password = read_password(from_stdin=argv[2:] == ["--password-stdin"])
        if len(password) < 8:
            print("Use at least 8 characters.", file=sys.stderr)
            return 1
        with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conn:
            print(f"Admin account '{argv[1]}' {create_admin(conn, argv[1], password)}.")
        return 0
    if not argv or argv[0] not in {"promote", "demote", "list"} or (argv[0] != "list" and len(argv) != 2):
        print(__doc__.strip(), file=sys.stderr)
        return 2
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conn:
        if argv[0] == "list":
            for user_id, email, role in conn.execute("SELECT id, email, role FROM auth.users ORDER BY id"):
                print(f"{user_id:>5}  {role:<5}  {email}")
            return 0
        role = "admin" if argv[0] == "promote" else "user"
        if not set_role(conn, argv[1], role):
            print(f"No account with email {argv[1]}", file=sys.stderr)
            return 1
        print(f"{argv[1]} is now {role}. Sign out and back in to get a token with the new role.")
        return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
