"""Optional HTTP Basic login. Enabled only when DC_PASSWORD is set.

Use HTTPS (reverse proxy) when other machines connect: Basic auth is not encrypted.
"""
import base64
import os
import secrets

from fastapi.responses import Response


def add_auth(app):
    password = os.environ.get("DC_PASSWORD")
    if not password:
        return
    user = os.environ.get("DC_USER", "engineer")
    expected = b"Basic " + base64.b64encode(f"{user}:{password}".encode())

    @app.middleware("http")
    async def check(request, call_next):
        given = request.headers.get("authorization", "").encode()
        if not secrets.compare_digest(given, expected):
            return Response(status_code=401, headers={"WWW-Authenticate": 'Basic realm="Drawing Checker"'})
        return await call_next(request)
