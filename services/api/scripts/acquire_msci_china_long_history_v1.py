#!/usr/bin/env python3
"""Acquire the bounded public MSCI China/EM/global monthly research panel."""

from __future__ import annotations

import csv
import hashlib
import json
import shutil
import subprocess
import tempfile
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/china-equity-v1/msci-public-history"
ENDPOINT = "https://app2.msci.com/products/service/index/indexmaster/downloadLevelData"
INDEX_CODES = {
    "msci_china": "302400",
    "msci_em": "891800",
    "msci_em_ex_china": "713021",
    "msci_acwi_imi": "664204",
    "msci_acwi_ex_china_imi": "146504",
    "msci_china_a": "718708",
    "msci_china_h": "128715",
    "msci_china_p_chip": "128754",
    "msci_china_red_chip": "128753",
    "msci_china_value": "105891",
    "msci_china_quality": "704072",
}


def read_converted_csv(path: Path) -> tuple[list[str], list[list[str]]]:
    with path.open(newline="", encoding="utf-8-sig") as handle:
        rows = list(csv.reader(handle))
    header_index = next((index for index, row in enumerate(rows) if row and row[0] == "Date"), None)
    if header_index is None:
        raise ValueError("converted MSCI workbook has no Date header")
    header = rows[header_index]
    data = []
    for row in rows[header_index + 1:]:
        if not row or not row[0].strip():
            continue
        try:
            datetime.strptime(row[0].strip(), "%b %d, %Y")
        except ValueError:
            continue
        data.append(row)
    data.sort(key=lambda row: datetime.strptime(row[0].strip(), "%b %d, %Y"))
    if len(header) != len(INDEX_CODES) + 1 or len(data) < 250:
        raise ValueError("converted MSCI workbook failed column or row-count contract")
    return header, data


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True, mode=0o700)
    params = {
        "output": "INDEX_LEVELS",
        "currency_symbol": "EUR",
        "index_variant": "NETR",
        "start_date": "19970131",
        "end_date": "20260828",
        "data_frequency": "END_OF_MONTH",
        "baseValue": "false",
        "index_codes": ",".join(INDEX_CODES.values()),
    }
    url = ENDPOINT + "?" + urllib.parse.urlencode(params)
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 CNE1 personal research"})
    with urllib.request.urlopen(request, timeout=60) as response:
        payload = response.read()
    if not payload.startswith(bytes.fromhex("d0cf11e0a1b11ae1")):
        raise ValueError("MSCI response is not an OLE workbook")
    workbook = OUT / "msci-cne1-monthly-eur-net.xls"
    workbook.write_bytes(payload)
    soffice = shutil.which("soffice")
    if soffice is None:
        raise RuntimeError("soffice is required to convert the legacy workbook")
    with tempfile.TemporaryDirectory(prefix="msci-cne1-") as temp_dir:
        subprocess.run(
            [soffice, "--headless", "--convert-to", "csv", "--outdir", temp_dir, str(workbook)],
            check=True, capture_output=True, text=True, timeout=60,
        )
        converted = Path(temp_dir) / "msci-cne1-monthly-eur-net.csv"
        header, rows = read_converted_csv(converted)
        normalized = OUT / "msci-cne1-monthly-eur-net.csv"
        with normalized.open("w", newline="", encoding="ascii") as handle:
            writer = csv.writer(handle, lineterminator="\n")
            writer.writerow(header)
            writer.writerows(rows)
    manifest = {
        "artifact": "msci_cne1_public_history_manifest_v1",
        "acquired_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_url": url,
        "source_role": "personal_research_long_history_and_stress_only",
        "redistribution": "raw_workbook_and_normalized_levels_remain_private",
        "convention": "monthly EUR MSCI net total return index levels",
        "requested_start": "1997-01-31",
        "first_returned_date": rows[0][0],
        "last_returned_date": rows[-1][0],
        "observations": len(rows),
        "columns": header,
        "index_codes": INDEX_CODES,
        "workbook_sha256": hashlib.sha256(workbook.read_bytes()).hexdigest(),
        "normalized_sha256": hashlib.sha256(normalized.read_bytes()).hexdigest(),
        "authority": {key: False for key in ("selection", "allocation", "deployment", "orders", "trades")},
    }
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="ascii")
    print(json.dumps(manifest, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
