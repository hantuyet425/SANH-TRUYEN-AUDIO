"""Provision the pinned public Truyen Doc Viet Piper epoch20 model, independently of NH."""
from __future__ import annotations

import argparse
import hashlib
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

MODEL_COMMIT = "37176d20b52c968ea7ad1973c81757833c758e3f"
MODEL_URL = f"https://codeload.github.com/hantuyet425/SANH-TRUYEN-AUDIO/zip/{MODEL_COMMIT}"
MODEL_FILES = {
    "truyendocviet.onnx": "16124f049a672dbb92526228f3b0e21e16372a00ff05b4ee080fa6a751eb8c31",
    "truyendocviet.onnx.json": "7e9a944e5d734b6cd8da933830c19a7f20de1aa890f067d41079a0cdf4e2437b",
}
MODEL_BYTES = 63_516_051
PART_SIZE = 700_000
PART_COUNT = 91


def matches(path: Path, expected: str) -> bool:
    if not path.is_file():
        return False
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == expected


def unpack_pinned_bundle(archive: Path, output: Path) -> None:
    """Reassemble ordered binary blobs; never extract arbitrary paths."""
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".tdv-unpack-", dir=output) as tmp:
        root=Path(tmp)
        with zipfile.ZipFile(archive) as z:
            names=z.namelist()
            parts={}
            for info in z.infolist():
                match=re.fullmatch(r"[^/]+/model/parts/(\d{3})\.bin", info.filename)
                if match:
                    i=int(match.group(1))
                    if i in parts:
                        raise RuntimeError("Duplicate TDV model part.")
                    parts[i]=info
            if set(parts) != set(range(PART_COUNT)):
                raise RuntimeError("Missing or unexpected TDV parts.")
            with (root/"truyendocviet.onnx").open("wb") as dst:
                for i in range(PART_COUNT):
                    expected=min(PART_SIZE, MODEL_BYTES-i*PART_SIZE)
                    if parts[i].file_size != expected:
                        raise RuntimeError("Incorrect TDV part size.")
                    with z.open(parts[i]) as src:
                        shutil.copyfileobj(src,dst)
            configs=[i for i in z.infolist() if re.fullmatch(r"[^/]+/model/truyendocviet\.onnx\.json", i.filename)]
            if len(configs)!=1 or configs[0].file_size>65536:
                raise RuntimeError("Invalid TDV config member.")
            (root/"truyendocviet.onnx.json").write_bytes(z.read(configs[0]))
        for name,expected in MODEL_FILES.items():
            if not matches(root/name,expected):
                raise RuntimeError(f"TDV model checksum mismatch: {name}")
        for name in MODEL_FILES:
            (root/name).replace(output/name)


def ensure_model(output: Path, *, verify_only: bool=False) -> None:
    output.mkdir(parents=True, exist_ok=True)
    if all(matches(output/name,expected) for name,expected in MODEL_FILES.items()):
        print("Verified TDV Piper epoch20 model/config.",flush=True)
        return
    if verify_only:
        raise RuntimeError("Missing or invalid verified TDV Piper model/config.")
    with tempfile.TemporaryDirectory(prefix=".tdv-download-",dir=output) as tmp:
        archive=Path(tmp)/"model.zip"
        print("Downloading pinned TDV Piper epoch20 model bundle.",flush=True)
        subprocess.run(["curl","--fail","--location","--show-error","--silent","--connect-timeout","10",
            "--max-time","180","--speed-time","30","--speed-limit","1024","--retry","1","--retry-delay","1",
            "--retry-max-time","240","--output",str(archive),MODEL_URL],check=True,timeout=260)
        if archive.stat().st_size>100_000_000:
            raise RuntimeError("Unexpected TDV archive size.")
        unpack_pinned_bundle(archive,output)
    print("Downloaded and verified TDV Piper epoch20 model/config.",flush=True)


def main() -> None:
    parser=argparse.ArgumentParser()
    parser.add_argument("--output",type=Path,default=Path("models"))
    parser.add_argument("--verify-only",action="store_true")
    args=parser.parse_args()
    ensure_model(args.output,verify_only=args.verify_only)


if __name__=="__main__":
    main()
