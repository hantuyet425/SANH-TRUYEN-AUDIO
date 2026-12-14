"""Provision the original NH Cloud model once, with bounded downloads and checksums."""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import subprocess
import tempfile

BASE_URL = "https://huggingface.co/nmh19xx/mhtools-piper-voices/resolve/main"
MODEL_FILES = {
    "ngochuyennew.onnx": "88bc21477831dd99759cff164f0ab270e258faf435d01741f0211ff8620255e2",
    "ngochuyennew.onnx.json": "c5d8d0f6564925f7b5933a6baf2dcb1529dd06fb6922da4a13ca3d6e7f09a26c",
}


def matches(path: Path, expected: str) -> bool:
    if not path.is_file():
        return False
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == expected


def ensure_model(output: Path, *, verify_only: bool = False) -> None:
    output.mkdir(parents=True, exist_ok=True)
    for name, expected in MODEL_FILES.items():
        destination = output / name
        if matches(destination, expected):
            print(f"Verified cached model file: {name}", flush=True)
            continue
        if verify_only:
            raise RuntimeError(f"Missing or invalid shared model file: {name}")
        print(f"Downloading original NH Cloud: {name}", flush=True)
        with tempfile.TemporaryDirectory(prefix=".piper-download-", dir=output) as temp:
            partial = Path(temp) / name
            subprocess.run([
                "curl", "--fail", "--location", "--show-error", "--silent",
                "--connect-timeout", "10", "--max-time", "60",
                "--speed-time", "15", "--speed-limit", "1024",
                "--retry", "1", "--retry-delay", "1", "--retry-max-time", "90",
                "--output", str(partial), f"{BASE_URL}/{name}",
            ], check=True, timeout=150)
            if not matches(partial, expected):
                raise RuntimeError(f"Downloaded model checksum mismatch: {name}")
            partial.replace(destination)
        print(f"Downloaded and verified: {name}", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=Path("models"))
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()
    ensure_model(args.output, verify_only=args.verify_only)


if __name__ == "__main__":
    main()
