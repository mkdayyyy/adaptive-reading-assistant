"""Generate or check the standalone T18 OpenAPI and JSON Schema."""

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from pydantic.json_schema import models_json_schema
from reading_sessions.api import create_app
from reading_sessions.models import (EventRequest, SessionCreate, RestoreRequest, Receipt,
                                     SessionSnapshot, RestoreResponse, SessionList,
                                     AdaptationRequest, AdaptationResponse, AdaptationState)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    _, schema = models_json_schema([(m, "validation") for m in (
        EventRequest, SessionCreate, RestoreRequest, Receipt, SessionSnapshot, RestoreResponse,
        SessionList, AdaptationRequest, AdaptationResponse, AdaptationState)], title="T18 v1 with T22")
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    for name, content in (("openapi.json", create_app().openapi()), ("schemas.json", schema)):
        path = ROOT / "contracts/t18" / name
        text = json.dumps(content, ensure_ascii=False, indent=2) + "\n"
        if args.check:
            if not path.exists() or path.read_text(encoding="utf-8") != text:
                raise SystemExit(f"Contract is stale: {path}")
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
    print("T18 OpenAPI and schemas are current.")


if __name__ == "__main__":
    main()
