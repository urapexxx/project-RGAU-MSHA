"""Run the local website from this folder."""

import argparse, os, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
os.environ.setdefault("POTATO_SCOUT_ROOT", str(ROOT))
os.environ.setdefault("POTATO_SCOUT_STATIC", str(ROOT / "frontend"))
os.environ.setdefault("POTATO_SCOUT_DB", str(ROOT / "runtime/scout.db"))
sys.path.insert(0, str(ROOT / "app"))
if __name__ == "__main__":
    import uvicorn

    p = argparse.ArgumentParser()
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8515)
    p.add_argument("--ssl-certfile")
    p.add_argument("--ssl-keyfile")
    a = p.parse_args()
    uvicorn.run(
        "web_server:app",
        host=a.host,
        port=a.port,
        ssl_certfile=a.ssl_certfile,
        ssl_keyfile=a.ssl_keyfile,
    )
