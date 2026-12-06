"""In-memory user storage."""


class Database:
    """Stores users in a dict keyed by username."""

    def __init__(self):
        self.users = {}

    def find_user(self, username):
        return self.users.get(username)

    def insert_user(self, username, password_hash):
        if username in self.users:
            raise ValueError(f"User {username!r} already exists")
        self.users[username] = {"username": username, "password_hash": password_hash}
        return self.users[username]


def get_connection():
    return Database()
