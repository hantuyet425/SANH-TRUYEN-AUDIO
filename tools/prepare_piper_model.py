"""Provision only the selected Piper voice with bounded downloads and checksums."""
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


# Immutable public community revision; original NH Cloud URL/checksums remain unchanged.
COMMUNITY_BASE_URL = "https://huggingface.co/congchualong/piper-voices/resolve/f792c6a4e0d8c628a109d7b0b54cc4c8ec1726d2"
COMMUNITY_FILES = {
    "piper-hoaimy": {
        "hoaimy.onnx": "9a2910a1b21767c7b7bd6971738bff382bfa92281e769e3e493a8952e1c7ea4e",
        "hoaimy.onnx.json": "2571321cfcee4321c81f3ca93c98ab9df7bbe0593a74e021b29ef9ac7e4555ae",
    },
    "piper-namminh": {
        "namminh.onnx": "f986c2f55187de5cf14221ded32bd3649a41680cd560cf917f7a359d00c70d7d",
        "namminh.onnx.json": "f1174778b1ced337843250fe04db651a044c379a6e5720946549186403b98076",
    },
}


def model_selection(voice: str) -> tuple[str, dict[str, str]]:
    if voice == "piper-ngochuyen":
        return BASE_URL, MODEL_FILES
    if voice in COMMUNITY_FILES:
        return COMMUNITY_BASE_URL, COMMUNITY_FILES[voice]
    raise ValueError(f"Unsupported Piper voice: {voice}")


def matches(path: Path, expected: str) -> bool:
    if not path.is_file():
        return False
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == expected


def ensure_model(output: Path, *, verify_only: bool = False, voice: str = "piper-ngochuyen") -> None:
    output.mkdir(parents=True, exist_ok=True)
    base_url, files = model_selection(voice)
    for name, expected in files.items():
        destination = output / name
        if matches(destination, expected):
            print(f"Verified cached model file: {name}", flush=True)
            continue
        if verify_only:
            raise RuntimeError(f"Missing or invalid shared model file: {name}")
        print(f"Downloading {voice}: {name}", flush=True)
        with tempfile.TemporaryDirectory(prefix=".piper-download-", dir=output) as temp:
            partial = Path(temp) / name
            subprocess.run([
                "curl", "--fail", "--location", "--show-error", "--silent",
                "--connect-timeout", "10", "--max-time", "60",
                "--speed-time", "15", "--speed-limit", "1024",
                "--retry", "1", "--retry-delay", "1", "--retry-max-time", "90",
                "--output", str(partial), f"{base_url}/{name}",
            ], check=True, timeout=150)
            if not matches(partial, expected):
                raise RuntimeError(f"Downloaded model checksum mismatch: {name}")
            partial.replace(destination)
        print(f"Downloaded and verified: {name}", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=Path("models"))
    parser.add_argument("--verify-only", action="store_true")
    parser.add_argument("--voice", choices=["piper-ngochuyen", *COMMUNITY_FILES], default="piper-ngochuyen")
    args = parser.parse_args()
    ensure_model(args.output, verify_only=args.verify_only, voice=args.voice)


if __name__ == "__main__":
    main()
