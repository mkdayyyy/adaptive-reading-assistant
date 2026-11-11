import argparse

import uvicorn

from .api import create_app


def main():
    parser = argparse.ArgumentParser(description="Run the standalone T18 session API")
    parser.add_argument("--database", default=None, help="Shared T03/T06/T16 SQLite file; default data/t18.sqlite")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=3018)
    args = parser.parse_args()
    uvicorn.run(create_app(args.database), host=args.host, port=args.port)


if __name__ == "__main__":
    main()
