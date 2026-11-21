"""Generate the native T18/T22/T25 schemas mounted in the shared API."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.app import create_app
from fastapi.openapi.utils import get_openapi


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    app = create_app(database_path=":memory:")
    routes = [r for r in app.routes if r.path.startswith(("/api/v1/sessions", "/api/v1/session-logs", "/api/v1/pilot"))]
    spec = get_openapi(title="Pilot session APIs", version="1.0.0", routes=routes)
    spec["paths"] = {p.removeprefix("/api/v1"): v for p, v in spec["paths"].items()}
    # Namespace native schemas to preserve the shared T03 JSON Schema names.
    schemas = spec.get("components", {}).get("schemas", {})
    spec["components"] = {"schemas": {"Pilot" + k: v for k, v in schemas.items()}}
    output = json.dumps(spec, ensure_ascii=False, indent=2).replace("#/components/schemas/", "#/components/schemas/Pilot") + "\n"
    target = ROOT / "contracts/pilot-openapi.json"
    if args.check:
        if target.read_text(encoding="utf-8") != output:
            raise SystemExit("Pilot contract is stale. Run npm run contract:build.")
    else:
        target.write_text(output, encoding="utf-8")


if __name__ == "__main__":
    main()
