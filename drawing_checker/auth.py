
"""Full-screen signup/login authentication for Drawing Checker."""

import os
import re
import hmac
import hashlib
import secrets
import sqlite3
import html

from pathlib import Path
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired

from fastapi import Form, Request
from fastapi.responses import (
    HTMLResponse,
    RedirectResponse,
    JSONResponse,
)

DATA_DIR = Path(os.environ.get("DC_DATA_DIR", "data"))
AUTH_DB = DATA_DIR / "users.db"
SECRET_FILE = DATA_DIR / "auth_secret.key"

COOKIE_NAME = "dc_session"
SESSION_HOURS = 12
ITERATIONS = 310000


def get_secret():
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    if not SECRET_FILE.exists():
        try:
            SECRET_FILE.write_text(
                secrets.token_urlsafe(48),
                encoding="utf-8"
            )
        except FileExistsError:
            pass

    return SECRET_FILE.read_text(encoding="utf-8").strip()


def connect_db():
    con = sqlite3.connect(AUTH_DB)
    con.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL COLLATE NOCASE UNIQUE,
            password_hash TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    con.commit()
    return con


def hash_password(password, salt=None):
    salt = salt or secrets.token_bytes(16)

    hashed = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode(),
        salt,
        ITERATIONS
    )

    return salt.hex() + ":" + hashed.hex()


def verify_password(password, stored):
    try:
        salt_hex, hash_hex = stored.split(":")
        salt = bytes.fromhex(salt_hex)

        candidate = hash_password(password, salt)
        return hmac.compare_digest(candidate, stored)

    except (ValueError, TypeError):
        return False


def login_page(error="", signup=False):
    error_html = (
        f'<div class="error">{html.escape(error)}</div>'
        if error else ""
    )

    if signup:
        heading = "Create your account"
        subtitle = "Register to access Drawing Checker"
        action = "/signup"
        button = "Create Account"
        switch = (
            'Already have an account? '
            '<a href="/login">Login</a>'
        )
        confirm = """
        <input type="password" name="confirm_password"
        placeholder="Confirm Password" required minlength="8">
        """
    else:
        heading = "Welcome Back"
        subtitle = "Login to Drawing Checker"
        action = "/login"
        button = "Login"
        switch = (
            'New user? '
            '<a href="/signup">Create an account</a>'
        )
        confirm = ""

    return f"""
    <!DOCTYPE html>
    <html lang="en">
    <head>
      <meta charset="UTF-8">
      <meta name="viewport"
            content="width=device-width, initial-scale=1">
      <title>Drawing Checker - Authentication</title>

      <style>
        * {{ box-sizing: border-box; }}

        body {{
          margin: 0;
          min-height: 100vh;
          font-family: Arial, sans-serif;
          background: #101827;
          display: flex;
          justify-content: center;
          align-items: center;
          padding: 20px;
          color: #fff;
        }}

        .container {{
          width: 100%;
          max-width: 430px;
          background: #1c293b;
          padding: 40px;
          border-radius: 18px;
          box-shadow: 0 20px 60px #0005;
        }}

        h1 {{ margin: 0 0 10px; }}

        .subtitle {{
          color: #aab7c9;
          margin-bottom: 30px;
        }}

        input {{
          width: 100%;
          padding: 15px;
          margin: 10px 0;
          border: 1px solid #40516a;
          border-radius: 8px;
          background: #101827;
          color: white;
          font-size: 15px;
        }}

        button {{
          width: 100%;
          padding: 15px;
          margin-top: 15px;
          border: 0;
          border-radius: 8px;
          background: #3478f6;
          color: white;
          font-size: 16px;
          font-weight: bold;
          cursor: pointer;
        }}

        button:hover {{ background: #2463d4; }}

        .switch {{
          text-align: center;
          margin-top: 25px;
          color: #aab7c9;
        }}

        a {{ color: #73a5ff; }}

        .error {{
          padding: 12px;
          background: #572c35;
          color: #ffb8c0;
          border-radius: 8px;
          margin-bottom: 15px;
        }}

        .logo {{
          font-size: 38px;
          margin-bottom: 20px;
        }}
      </style>
    </head>

    <body>
      <div class="container">
        <div class="logo">📐</div>
        <h1>{heading}</h1>
        <div class="subtitle">{subtitle}</div>

        {error_html}

        <form method="POST" action="{action}">
          <input name="username"
                 placeholder="User ID"
                 required minlength="3" maxlength="32"
                 autocomplete="username"
                 pattern="[A-Za-z0-9_.-]+">

          <input type="password"
                 name="password"
                 placeholder="Password"
                 required minlength="8"
                 autocomplete="new-password">

          {confirm}

          <button type="submit">{button}</button>
        </form>

        <div class="switch">{switch}</div>
      </div>
    </body>
    </html>
    """


def add_auth(app):
    """Install account registration, login and protected sessions."""

    serializer = URLSafeTimedSerializer(
        get_secret(),
        salt="drawing-checker-session"
    )

    def valid_session(request):
        token = request.cookies.get(COOKIE_NAME)

        if not token:
            return False

        try:
            data = serializer.loads(
                token,
                max_age=SESSION_HOURS * 60 * 60
            )
            return bool(data.get("username"))

        except (BadSignature, SignatureExpired):
            return False

    def set_session(response, username):
        token = serializer.dumps({"username": username})

        response.set_cookie(
            COOKIE_NAME,
            token,
            max_age=SESSION_HOURS * 60 * 60,
            httponly=True,
            secure=os.environ.get("DC_COOKIE_SECURE") == "1",
            samesite="lax",
            path="/"
        )

    @app.middleware("http")
    async def authentication(request: Request, call_next):

        path = request.url.path

        public_paths = {"/login", "/signup", "/logout"}

        if path in public_paths:
            return await call_next(request)

        if valid_session(request):
            return await call_next(request)

        if path.startswith("/api/") or path == "/api":
            return JSONResponse(
                {"detail": "Authentication required"},
                status_code=401
            )

        return RedirectResponse("/login", status_code=303)

    @app.get("/login", response_class=HTMLResponse)
    def login():
        return HTMLResponse(login_page())

    @app.post("/login")
    def login_post(
        username: str = Form(...),
        password: str = Form(...)
    ):
        username = username.strip()

        con = connect_db()
        try:
            row = con.execute(
                "SELECT password_hash FROM users WHERE username=?",
                (username,)
            ).fetchone()
        finally:
            con.close()

        if not row or not verify_password(password, row[0]):
            return HTMLResponse(
                login_page("Invalid User ID or Password."),
                status_code=401
            )

        response = RedirectResponse("/", status_code=303)
        set_session(response, username)
        return response

    @app.get("/signup", response_class=HTMLResponse)
    def signup():
        return HTMLResponse(login_page(signup=True))

    @app.post("/signup")
    def signup_post(
        username: str = Form(...),
        password: str = Form(...),
        confirm_password: str = Form(...)
    ):
        username = username.strip()

        if not re.fullmatch(r"[A-Za-z0-9_.-]{3,32}", username):
            return HTMLResponse(
                login_page(
                    "User ID must be 3-32 characters and contain only letters, numbers, _, . or -.",
                    signup=True
                ),
                status_code=400
            )

        if len(password) < 8:
            return HTMLResponse(
                login_page(
                    "Password must contain at least 8 characters.",
                    signup=True
                ),
                status_code=400
            )

        if password != confirm_password:
            return HTMLResponse(
                login_page("Passwords do not match.", signup=True),
                status_code=400
            )

        con = connect_db()

        try:
            con.execute(
                "INSERT INTO users (username, password_hash) VALUES (?, ?)",
                (username, hash_password(password))
            )
            con.commit()

        except sqlite3.IntegrityError:
            return HTMLResponse(
                login_page("This User ID already exists.", signup=True),
                status_code=409
            )

        finally:
            con.close()

        response = RedirectResponse("/", status_code=303)
        set_session(response, username)
        return response

    @app.post("/logout")
    def logout():
        response = RedirectResponse("/login", status_code=303)
        response.delete_cookie(COOKIE_NAME, path="/")
        return response
