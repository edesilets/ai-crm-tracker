"""Admin commands. Run inside the crm container:

docker compose exec crm python -m app.cli create-user you@example.com "Name" --admin
docker compose exec crm python -m app.cli set-password you@example.com
"""

import argparse
import getpass
import sys

from sqlalchemy import select

from .db import SessionLocal
from .models import User
from .security import hash_password

MIN_PASSWORD = 10


def _read_password(from_stdin: bool) -> str:
    if from_stdin:
        password = sys.stdin.readline().rstrip("\n")
    else:
        password = getpass.getpass("Password: ")
        if getpass.getpass("Repeat password: ") != password:
            sys.exit("Passwords don't match")
    if len(password) < MIN_PASSWORD:
        sys.exit(f"Password must be at least {MIN_PASSWORD} characters")
    return password


def create_user(args: argparse.Namespace) -> None:
    password = _read_password(args.password_stdin)
    with SessionLocal() as db:
        email = args.email.lower()
        if db.scalar(select(User).where(User.email == email)):
            sys.exit(f"User {email} already exists")
        db.add(
            User(
                email=email,
                full_name=args.full_name,
                is_admin=args.admin,
                password_hash=hash_password(password),
            )
        )
        db.commit()
    print(f"Created {'admin' if args.admin else 'user'} {email}")


def set_password(args: argparse.Namespace) -> None:
    password = _read_password(args.password_stdin)
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == args.email.lower()))
        if user is None:
            sys.exit(f"No user {args.email}")
        user.password_hash = hash_password(password)
        user.is_active = True
        db.commit()
    print(f"Password updated for {user.email}")


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(required=True)

    p = sub.add_parser("create-user", help="Create a login")
    p.add_argument("email")
    p.add_argument("full_name")
    p.add_argument("--admin", action="store_true", help="Can manage users")
    p.add_argument("--password-stdin", action="store_true")
    p.set_defaults(func=create_user)

    p = sub.add_parser("set-password", help="Reset a password (and reactivate)")
    p.add_argument("email")
    p.add_argument("--password-stdin", action="store_true")
    p.set_defaults(func=set_password)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
