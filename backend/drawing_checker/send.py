"""Upload a drawing to the running web app and open it in the React UI.

python -m drawing_checker.send part.dxf --category plate
"""
import argparse
import os
import sys
import webbrowser

import httpx


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file")
    parser.add_argument("--category", default="default")
    args = parser.parse_args()
    url = os.environ.get("DC_URL", "http://127.0.0.1:8000").rstrip("/")
    password = os.environ.get("DC_PASSWORD")
    auth = (os.environ.get("DC_USER", "engineer"), password) if password else None
    try:
        with open(args.file, "rb") as handle:
            reply = httpx.post(f"{url}/api/check", files={"file": (os.path.basename(args.file), handle)},
                               data={"category": args.category}, auth=auth, timeout=300)
        reply.raise_for_status()
    except httpx.HTTPError as error:
        sys.exit(f"Could not send to {url}. Is run_web.bat running? {error}")
    webbrowser.open(f"{url}/runs/{reply.json()['id']}")


if __name__ == "__main__":
    main()
