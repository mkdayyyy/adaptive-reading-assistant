"""Run with `python -m backend.server [--reload]`."""

import argparse
import os
from pathlib import Path
import sys

import uvicorn
from dotenv import load_dotenv


def main() -> None:
    # Keep Vietnamese CLI messages readable in Windows terminals and npm pipes.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    root = Path(__file__).resolve().parent.parent
    load_dotenv(root / ".env")
    parser = argparse.ArgumentParser(description="Trạm đọc — FastAPI + SQLite")
    parser.add_argument("--reload", action="store_true", help="Tự tải lại khi sửa mã Python.")
    args = parser.parse_args()
    try:
        port = int(os.getenv("PORT", "3000"))
        if not 0 <= port <= 65535:
            raise ValueError
    except ValueError:
        parser.error("PORT cần là số nguyên từ 0 đến 65535.")
    uvicorn.run(
        "backend.app:app", host=os.getenv("HOST", "127.0.0.1"), port=port,
        reload=args.reload, reload_dirs=[str(root / "backend")] if args.reload else None,
    )


if __name__ == "__main__":
    main()
