"""Produce counts for comparing a rehearsal session with forms without counting retries twice."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.log_review import summarize

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("logs", type=Path, help="Pilot export in JSONL")
parser.add_argument("--output", type=Path, required=True)
args = parser.parse_args()
value = summarize(json.loads(line) for line in args.logs.read_text(encoding="utf-8").splitlines() if line.strip())
args.output.parent.mkdir(parents=True, exist_ok=True)
args.output.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(json.dumps(value, ensure_ascii=False))
