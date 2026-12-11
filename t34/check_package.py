"""Verify a T34 archive and optionally extract it into a new empty directory."""
import argparse
import hashlib
import json
from pathlib import Path
import zipfile

from package import LEGACY_APP_COMMIT, PACKAGE_SCHEMA, PREFIX, scan


def verify(path):
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        if len(names) != len(set(names)) or any(not n.startswith(PREFIX) for n in names):
            raise ValueError("Duplicate entries or wrong archive root")
        metadata = json.loads(archive.read(PREFIX + "T34-PACKAGE.json"))
        expected = {PREFIX + name for name in metadata["files"]} | {PREFIX + "T34-PACKAGE.json"}
        if set(names) != expected:
            raise ValueError("Archive files differ from the package manifest")
        schema = metadata["schema"]
        if schema == "t34.package.v1":
            if metadata["application_commit"] != LEGACY_APP_COMMIT:
                raise ValueError("Application revision differs from T34")
        elif schema != PACKAGE_SCHEMA:
            raise ValueError("Unsupported package schema: " + schema)
        for name in names:
            content = archive.read(name)
            relative = name.removeprefix(PREFIX)
            scan(relative, content)
            if relative in metadata["files"] and hashlib.sha256(content).hexdigest() != metadata["files"][relative]:
                raise ValueError("Package checksum mismatch: " + relative)
        frozen = json.loads(archive.read(PREFIX + "config/research-manifest.json"))
        if frozen["release_id"] != metadata["research_release_id"]:
            raise ValueError("Release identity does not match package metadata")
        for name, expected_hash in frozen["files"].items():
            content = archive.read(PREFIX + name)
            if not name.endswith(".pdf"):
                content = content.replace(b"\r\n", b"\n")
            if hashlib.sha256(content).hexdigest() != expected_hash:
                raise ValueError("Frozen release content changed: " + name)
    report = {"passed": True, "sha256": hashlib.sha256(Path(path).read_bytes()).hexdigest(), "file_count": len(names),
              "release_id": frozen["release_id"], "external_confirmation": metadata["external_confirmation"]}
    if schema == "t34.package.v1":
        report["application_commit"] = metadata["application_commit"]
    return report


def extract(path, destination):
    report = verify(path)
    destination = destination.resolve()
    if destination.exists():
        raise ValueError("Extraction destination must be new to avoid mixing installations")
    destination.mkdir(parents=True)
    with zipfile.ZipFile(path) as archive:
        for name in archive.namelist():
            target = destination / name
            if not target.resolve().is_relative_to(destination):
                raise ValueError("Extraction target escaped the requested directory")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(archive.read(name))
    report["extracted_to"] = str(destination / PREFIX)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--extract", type=Path)
    args = parser.parse_args()
    print(json.dumps(extract(args.archive, args.extract) if args.extract else verify(args.archive), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
