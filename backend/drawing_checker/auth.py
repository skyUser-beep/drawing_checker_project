"""Account storage and secure server-side sessions for Drawing Checker."""
import hashlib
import hmac
import os
import secrets
import sqlite3
import threading
import time


SESSION_COOKIE = "dc_session"
SESSION_LIFETIME = 60 * 60 * 24 * 7
SCRYPT_N = 2**14


class AuthStore:
    """Store accounts and hashed session tokens in a separate SQLite database."""

    def __init__(self, path):
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self.lock = threading.RLock()
        self.con = sqlite3.connect(path, check_same_thread=False, timeout=30)
        self.con.row_factory = sqlite3.Row
        self.con.execute("PRAGMA foreign_keys = ON")

        self.con.executescript("""
            CREATE TABLE IF NOT EXISTS accounts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT NOT NULL COLLATE NOCASE UNIQUE,
                password_hash TEXT NOT NULL,
                created REAL NOT NULL,
                role TEXT NOT NULL DEFAULT 'user'
            );

            CREATE TABLE IF NOT EXISTS sessions (
                token_hash TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
                expires REAL NOT NULL
            );

            CREATE INDEX IF NOT EXISTS sessions_user_id ON sessions(user_id);
        """)

        # Upgrade existing account databases without removing account data.
        columns = {
            row["name"]
            for row in self.con.execute("PRAGMA table_info(accounts)")
        }
        if "role" not in columns:
            self.con.execute(
                "ALTER TABLE accounts ADD COLUMN role TEXT NOT NULL DEFAULT 'user'"
            )

        self.con.commit()

    @staticmethod
    def _password_hash(password, salt=None):
        salt = salt or secrets.token_bytes(16)
        derived = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=SCRYPT_N,
            r=8,
            p=1,
            dklen=32,
        )
        return f"scrypt${SCRYPT_N}${salt.hex()}${derived.hex()}"

    @staticmethod
    def _verify_password(password, stored):
        try:
            algorithm, n_value, salt_hex, expected_hex = stored.split("$", 3)
            if algorithm != "scrypt" or int(n_value) != SCRYPT_N:
                return False
            actual = AuthStore._password_hash(
                password, bytes.fromhex(salt_hex)
            )
            return hmac.compare_digest(actual, stored)
        except (ValueError, TypeError):
            return False

    def create_account(self, name, email, password):
        name = name.strip()
        email = email.strip().lower()

        if not name or len(name) > 100:
            raise ValueError("Enter a name of up to 100 characters.")
        if not email or len(email) > 254 or "@" not in email:
            raise ValueError("Enter a valid email address.")
        if len(password) < 12:
            raise ValueError("Use a password with at least 12 characters.")
        if len(password) > 1024:
            raise ValueError("Password is too long.")

        password_hash = self._password_hash(password)

        with self.lock:
            try:
                cur = self.con.execute(
                    """INSERT INTO accounts
                       (name,email,password_hash,created)
                       VALUES(?,?,?,?)""",
                    (name, email, password_hash, time.time()),
                )
                self.con.commit()
            except sqlite3.IntegrityError:
                raise ValueError("An account with that email already exists.")
            return self.get_account(cur.lastrowid)

    def get_account(self, user_id):
        with self.lock:
            row = self.con.execute(
                "SELECT id,name,email,created,role FROM accounts WHERE id=?",
                (user_id,),
            ).fetchone()
            return dict(row) if row else None

    def set_admin(self, email):
        """Promote an existing account from trusted local administration."""
        with self.lock:
            cur = self.con.execute(
                "UPDATE accounts SET role='admin' WHERE email=? COLLATE NOCASE",
                (email.strip(),),
            )
            self.con.commit()
            return cur.rowcount == 1

    def authenticate(self, email, password):
        with self.lock:
            row = self.con.execute(
                """SELECT id,password_hash FROM accounts
                   WHERE email=? COLLATE NOCASE""",
                (email.strip(),),
            ).fetchone()

        if not row or not self._verify_password(password, row["password_hash"]):
            return None
        return self.get_account(row["id"])

    def create_session(self, user_id):
        token = secrets.token_urlsafe(32)
        token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        expires = time.time() + SESSION_LIFETIME

        with self.lock:
            self.con.execute(
                "INSERT INTO sessions(token_hash,user_id,expires) VALUES(?,?,?)",
                (token_hash, user_id, expires),
            )
            self.con.execute(
                "DELETE FROM sessions WHERE expires<=?", (time.time(),)
            )
            self.con.commit()

        return token, expires

    def get_session_account(self, token):
        if not token:
            return None

        token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        with self.lock:
            row = self.con.execute(
                """SELECT accounts.id,accounts.name,accounts.email,
                          accounts.created,accounts.role
                   FROM sessions
                   JOIN accounts ON accounts.id=sessions.user_id
                   WHERE sessions.token_hash=? AND sessions.expires>?""",
                (token_hash, time.time()),
            ).fetchone()

            if not row:
                self.con.execute(
                    "DELETE FROM sessions WHERE token_hash=?", (token_hash,)
                )
                self.con.commit()
                return None

            return dict(row)

    def delete_session(self, token):
        if not token:
            return
        token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        with self.lock:
            self.con.execute(
                "DELETE FROM sessions WHERE token_hash=?", (token_hash,)
            )
            self.con.commit()
