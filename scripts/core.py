"""Verify the pinned upstream archive and materialize it without overwriting local edits."""

from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile

root = Path(__file__).resolve().parents[1]
archive = root / "vendor/bch-stratum-core.zip"
digest, revision = (root / "vendor/core.lock").read_text().split()
if sha256(archive.read_bytes()).hexdigest() != digest:
    raise SystemExit("Core digest mismatch")
with ZipFile(archive) as z:
    if z.comment.decode() != revision:
        raise SystemExit("Core commit mismatch")
    dest = root / ".work/core"
    if dest.resolve() != dest:
        raise SystemExit("Unexpected destination")
    if dest.exists():
        for entry in z.infolist():
            if entry.is_dir():
                continue
            file = dest / entry.filename
            if (
                file.resolve() != file
                or not file.is_file()
                or file.read_bytes() != z.read(entry)
            ):
                raise SystemExit(
                    "Different core source detected. Preserve any edits and move .work/core aside before retrying."
                )
    else:
        z.extractall(dest)
print(revision)
