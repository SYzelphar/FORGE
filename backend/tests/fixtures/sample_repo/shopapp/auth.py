"""Password hashing and login."""

import hashlib

from shopapp.db import Database

SALT = "forge-demo"


def hash_password(password):
    return hashlib.sha256((SALT + password).encode("utf-8")).hexdigest()


def verify_password(password, password_hash):
    return hash_password(password) == password_hash


def login(username, password, db: Database):
    """Return the user record if the credentials are valid, otherwise None."""
    user = db.find_user(username)
    if user is None:
        return None
    if not verify_password(password, user["password_hash"]):
        return None
    return user
