"""One-time helper to download and SHA-256 verify SenseVoice-Small (ONNX int8).

Kept intentionally outside `src/voice_typist/` so the desktop runtime itself
remains 100% zero-downloader and passes the strict AST zero-backdoor audit.
"""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import shutil
import sys
import tarfile
from urllib.parse import urlparse
import urllib.request

MODEL_SUBDIR = "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17"
DEFAULT_ARCHIVE_URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/"
    f"{MODEL_SUBDIR}.tar.bz2"
)

# Official SHA-256 digests for k2-fsa/sherpa-onnx SenseVoice-Small int8 (2024-07-17)
EXPECTED_FILE_SHA256: dict[str, str] = {
    "model.int8.onnx": "c71f0ce00bec95b07744e116345e33d8cbbe08cef896382cf907bf4b51a2cd51",
    "tokens.txt": "f449eb28dc567533d7fa59be34e2abca8784f771850c78a47fb731a31429a1dc",
}

DOWNLOAD_TIMEOUT_SEC = 30
CHUNK_SIZE = 64 * 1024


def validate_download_url(url: str) -> str:
    """Allow strictly http:// or https:// download URLs."""
    cleaned = (url or "").strip()
    parsed = urlparse(cleaned)
    if parsed.scheme not in ("https", "http") or not parsed.netloc:
        raise ValueError(f"Unsupported download URL (only http/https allowed): {url!r}")
    return cleaned


def compute_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest().lower()


def verify_model_checksums(target_dir: Path) -> list[str]:
    """Verify SHA-256 digests of expected extracted weight files; returns list of errors."""
    errors: list[str] = []
    for rel_name, expected in EXPECTED_FILE_SHA256.items():
        fpath = target_dir / rel_name
        if not fpath.is_file():
            errors.append(f"Missing expected file: {rel_name}")
            continue
        actual = compute_sha256(fpath)
        if actual != expected:
            errors.append(
                f"SHA-256 mismatch for {rel_name}: expected {expected}, got {actual}"
            )
    return errors


def _safe_extract_tar(archive_path: Path, dest_dir: Path) -> None:
    """Extract tar.bz2 while blocking symlinks, hardlinks, special files, and path traversal."""
    dest_resolved = dest_dir.resolve()
    with tarfile.open(archive_path, "r:bz2") as tf:
        members = tf.getmembers()
        for member in members:
            # Strictly allow ONLY regular files and directories (blocks CVE-2007-4559 symlink/hardlink escapes)
            if not (member.isfile() or member.isdir()):
                raise RuntimeError(
                    f"Blocked unsafe non-regular archive entry ({member.type!r}): {member.name!r}"
                )
            raw_path = Path(member.name)
            if raw_path.is_absolute() or raw_path.drive or ".." in raw_path.parts:
                raise RuntimeError(f"Blocked unsafe archive path: {member.name!r}")
            target = (dest_resolved / raw_path).resolve()
            if dest_resolved not in target.parents and target != dest_resolved:
                raise RuntimeError(f"Blocked archive path escaping destination: {member.name!r}")

        if sys.version_info >= (3, 12):
            tf.extractall(dest_resolved, members=members, filter="data")
        else:
            tf.extractall(dest_resolved, members=members)


def _download_with_progress(url: str, target_path: Path) -> None:
    safe_url = validate_download_url(url)
    print(f"Downloading SenseVoice-Small ONNX int8 model:\n  {safe_url}")
    req = urllib.request.Request(safe_url, headers={"User-Agent": "QianmianVoice-Downloader/1.3"})
    with urllib.request.urlopen(req, timeout=DOWNLOAD_TIMEOUT_SEC) as resp:
        total_header = resp.headers.get("Content-Length")
        total_size = int(total_header) if total_header and total_header.isdigit() else 0
        downloaded = 0
        with target_path.open("wb") as out:
            while True:
                chunk = resp.read(CHUNK_SIZE)
                if not chunk:
                    break
                out.write(chunk)
                downloaded += len(chunk)
                if total_size > 0:
                    pct = min(100.0, downloaded * 100.0 / total_size)
                    mb_done = downloaded / (1024 * 1024)
                    mb_total = total_size / (1024 * 1024)
                    sys.stdout.write(f"\r  Progress: {pct:5.1f}% ({mb_done:5.1f} / {mb_total:5.1f} MB)")
                    sys.stdout.flush()
    print()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Download and verify official k2-fsa/sherpa-onnx SenseVoice-Small (int8 ONNX) weights."
    )
    parser.add_argument(
        "--url",
        default=DEFAULT_ARCHIVE_URL,
        help="Optional custom http(s) mirror URL for the .tar.bz2 archive.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-download even if verified model.int8.onnx and tokens.txt already exist.",
    )
    parser.add_argument(
        "--skip-checksum",
        action="store_true",
        help="Skip SHA-256 verification (not recommended; only for custom fine-tuned weights).",
    )
    args = parser.parse_args()

    project_root = Path(__file__).resolve().parents[1]
    models_dir = project_root / "models"
    target_dir = models_dir / MODEL_SUBDIR

    if not args.force and target_dir.is_dir():
        if args.skip_checksum:
            if (target_dir / "model.int8.onnx").is_file() and (target_dir / "tokens.txt").is_file():
                print(f"Model already present: {target_dir}")
                return 0
        elif not verify_model_checksums(target_dir):
            print(f"Model already present and SHA-256 verified: {target_dir}")
            return 0

    models_dir.mkdir(parents=True, exist_ok=True)
    archive_path = models_dir / f"{MODEL_SUBDIR}.tar.bz2"

    try:
        _download_with_progress(args.url, archive_path)
        if target_dir.exists():
            shutil.rmtree(target_dir)
        print(f"Safely extracting archive into {models_dir} ...")
        _safe_extract_tar(archive_path, models_dir)
    finally:
        if archive_path.exists():
            archive_path.unlink()

    if not args.skip_checksum:
        errors = verify_model_checksums(target_dir)
        if errors:
            if target_dir.exists():
                shutil.rmtree(target_dir, ignore_errors=True)
            print("Error: SHA-256 verification failed; unverified files were removed:", file=sys.stderr)
            for err in errors:
                print(f"  - {err}", file=sys.stderr)
            return 1
        print("SHA-256 integrity verified for model.int8.onnx and tokens.txt.")
    elif not ((target_dir / "model.int8.onnx").is_file() and (target_dir / "tokens.txt").is_file()):
        print("Error: expected model.int8.onnx and tokens.txt were not found after extraction.", file=sys.stderr)
        return 1

    print(f"Done! Local SenseVoice model is ready at:\n  {target_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
