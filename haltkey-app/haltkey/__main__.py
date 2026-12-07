"""Run with:  python -m haltkey   (then open http://127.0.0.1:8000)"""

import argparse

import uvicorn


def main() -> None:
    p = argparse.ArgumentParser(description="Haltkey venue demo server")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--reload", action="store_true", help="auto-reload on code changes")
    a = p.parse_args()
    print(f"Haltkey running at http://{a.host}:{a.port}  (API docs at /docs)")
    uvicorn.run("haltkey.api:app", host=a.host, port=a.port, reload=a.reload)


if __name__ == "__main__":
    main()
