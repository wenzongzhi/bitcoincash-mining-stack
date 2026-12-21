"""Create build evidence without bundling local state."""

import datetime
import hashlib
import json
import os
import platform
import subprocess
import sys
import tomllib
from importlib import metadata
from pathlib import Path

version = tomllib.loads(Path("pyproject.toml").read_text())["project"]["version"]


def sha(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def source_revision():
    # git archive expands SOURCE_REVISION. A source ZIP has no .git directory.
    revision = Path("SOURCE_REVISION").read_text("ascii").strip()
    if len(revision) == 40 and all(ch in "0123456789abcdef" for ch in revision):
        return revision
    return subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()


def notices():
    lines = [
        Path("LICENSE").read_text("utf8"),
        "bch-stratum-core Apache-2.0 " + Path("vendor/core.lock").read_text(),
    ]
    for line in Path("requirements.lock").read_text().splitlines():
        try:
            dist = metadata.distribution(line.split("==")[0])
        except metadata.PackageNotFoundError:
            continue
        lines.append(
            dist.name
            + " "
            + dist.version
            + " "
            + (
                dist.metadata.get("License-Expression")
                or dist.metadata.get("License")
                or ""
            )
        )
        for f in dist.files or ():
            if f.name.lower().startswith(("license", "copying", "notice")):
                lines.append(f.locate().read_text("utf8", errors="replace"))
    if os.name == "nt":
        lines.append(Path("packaging/windows/WinSW-LICENSE.txt").read_text("utf8"))
    lines.append(
        (Path(sys.base_prefix) / "LICENSE.txt").read_text("utf8")
        if (Path(sys.base_prefix) / "LICENSE.txt").exists()
        else "Python PSF License https://docs.python.org/3/license.html"
    )
    Path("dist/THIRD-PARTY-NOTICES.txt").write_text("\n\n".join(lines), "utf8")


if __name__ == "__main__":
    if sys.argv[1] == "version":
        print(version)
    elif sys.argv[1] == "notices":
        notices()
    else:
        file = Path(sys.argv[1])
        manifest = dict(
            product_version=version,
            target=file.name,
            bytes=file.stat().st_size,
            sha256=sha(file),
            platform=platform.platform(),
            python=platform.python_version(),
            pyinstaller=metadata.version("pyinstaller"),
            core=Path("vendor/core.lock").read_text().split()[1],
            requirements_sha256=sha(Path("requirements.lock")),
            schema_versions=dict(core=1, stats=1, web=1),
            commit=source_revision(),
            build_time=datetime.datetime.now(datetime.timezone.utc).isoformat(),
            tests="See test-report.md and workflow logs",
            distribution="PRE-RELEASE",
        )
        file.with_suffix(".json").write_text(json.dumps(manifest, indent=2), "utf8")
        file.with_suffix(".sha256").write_text(f"{sha(file)}  {file.name}\n", "utf8")
