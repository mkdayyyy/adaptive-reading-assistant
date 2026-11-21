"""Run Uvicorn with a stdin shutdown signal so Windows releases the test DB."""

from pathlib import Path
import os
import sys
from threading import Thread

import uvicorn
from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def main() -> None:
    load_dotenv(os.getenv("T25_ENV_FILE", Path(__file__).resolve().parent.parent / ".env"))
    server = uvicorn.Server(uvicorn.Config(
        "backend.app:app", host=os.getenv("HOST", "127.0.0.1"), port=int(os.getenv("PORT", "4173")), timeout_graceful_shutdown=5,
    ))

    def shutdown_on_input() -> None:
        sys.stdin.readline()
        server.should_exit = True

    Thread(target=shutdown_on_input, daemon=True).start()
    server.run()


if __name__ == "__main__":
    main()
