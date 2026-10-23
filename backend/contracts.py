"""Validate the shared API schemas without coercing request or response data."""

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from jsonschema import Draft7Validator

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SCHEMAS = json.loads((PROJECT_ROOT / "contracts/schemas.json").read_text(encoding="utf-8"))


class ContractError(ValueError):
    def __init__(self, name: str, issues: list[dict]) -> None:
        super().__init__(f"Payload does not satisfy {name}")
        self.issues = issues


@lru_cache(maxsize=None)
def _validator(name: str) -> Draft7Validator:
    if name not in SCHEMAS["$defs"]:
        raise ValueError(f"Unknown contract: {name}")
    schema = {**SCHEMAS, "$ref": f"#/$defs/{name}"}
    Draft7Validator.check_schema(schema)
    return Draft7Validator(schema)


def validate(name: str, data: Any) -> Any:
    errors = list(_validator(name).iter_errors(data))
    if errors:
        issues = [
            {
                "instancePath": "/" + "/".join(
                    str(part).replace("~", "~0").replace("/", "~1") for part in error.path
                ) if error.path else "",
                "keyword": error.validator,
                "message": error.message,
            }
            for error in errors
        ]
        raise ContractError(name, issues)
    return data
