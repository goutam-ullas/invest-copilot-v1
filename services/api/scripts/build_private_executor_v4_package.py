"""Build the deterministic isolated Stage 4 private executor zip application."""

from __future__ import annotations

import hashlib
import zipfile
from pathlib import Path


API_ROOT = Path(__file__).resolve().parents[1]
OUTPUT = API_ROOT / "private-runtime/stage4-private-executor-v4.pyz"
SOURCES = {
    "app/fund_policy/private_execution_permit_v4.py": API_ROOT / "app/fund_policy/private_execution_permit_v4.py",
    "app/fund_policy/private_evidence_parser_v5.py": API_ROOT / "app/fund_policy/private_evidence_parser_v5.py",
    "app/fund_policy/lower_data_ten_candidate_kernel_v5_neutral.py": API_ROOT / "app/fund_policy/lower_data_ten_candidate_kernel_v5_neutral.py",
    "app/fund_policy/private_ten_candidate_worker_v4.py": API_ROOT / "app/fund_policy/private_ten_candidate_worker_v4.py",
}
MAIN = b"from app.fund_policy.private_ten_candidate_worker_v4 import main\nraise SystemExit(main())\n"


def build(*, output: Path = OUTPUT, source_overrides: dict[str, bytes] | None = None) -> str:
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_suffix(".pyz.tmp")
    source_bytes = {name: path.read_bytes() for name, path in SOURCES.items()}
    source_bytes.update(source_overrides or {})
    entries = {
        "__main__.py": MAIN,
        "app/__init__.py": b"",
        "app/fund_policy/__init__.py": b"",
        **source_bytes,
    }
    with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name in sorted(entries):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            info.create_system = 3
            archive.writestr(info, entries[name], compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    temporary.replace(output)
    return hashlib.sha256(output.read_bytes()).hexdigest()


if __name__ == "__main__":
    print(build())
