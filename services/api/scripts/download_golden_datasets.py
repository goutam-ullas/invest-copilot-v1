#!/usr/bin/env python3
"""Download external benchmark datasets for eval suite.

Fetches from HuggingFace Hub and writes to tests/golden/.
Re-run to refresh datasets.

Usage:
    cd services/api
    python scripts/download_golden_datasets.py
"""
from __future__ import annotations

import csv
import io
import json
import random
import zipfile
from pathlib import Path

GOLDEN_DIR = Path(__file__).resolve().parent.parent / "tests" / "golden"


def download_financial_phrasebank():
<<<<<<< HEAD
    """Download Financial PhraseBank dataset (~2,264 sentences for allagree)."""
=======
    """Download Financial PhraseBank dataset (~4,840 sentences)."""
>>>>>>> aedf7f7 (feat: 67 external benchmark tests + evals dashboard UI)
    from huggingface_hub import hf_hub_download

    print("Downloading Financial PhraseBank...")
    zip_path = hf_hub_download(
        repo_id="takala/financial_phrasebank",
        filename="data/FinancialPhraseBank-v1.0.zip",
        repo_type="dataset",
    )

    out = GOLDEN_DIR / "financial_phrasebank_full.csv"
    count = 0

    with zipfile.ZipFile(zip_path) as zf:
<<<<<<< HEAD
=======
        # Find the allagree file
>>>>>>> aedf7f7 (feat: 67 external benchmark tests + evals dashboard UI)
        target = [n for n in zf.namelist() if "allagree" in n.lower()]
        if not target:
            target = [n for n in zf.namelist() if n.endswith(".txt")]
        fname = target[0]

        with zf.open(fname) as f:
            content = f.read().decode("utf-8", errors="replace")

        with open(out, "w", newline="") as csvf:
            writer = csv.writer(csvf)
            writer.writerow(["sentence", "label"])
            for line in content.strip().split("\n"):
                line = line.strip()
                if not line:
                    continue
<<<<<<< HEAD
=======
                # Format: sentence@label
>>>>>>> aedf7f7 (feat: 67 external benchmark tests + evals dashboard UI)
                if "@" in line:
                    parts = line.rsplit("@", 1)
                    sentence = parts[0].strip()
                    label = parts[1].strip().lower()
                    writer.writerow([sentence, label])
                    count += 1

    print(f"  Wrote {count} sentences to {out.name}")


def download_fiqa_sentiment():
    """Download 500-sample subset of FiQA sentiment dataset."""
    from huggingface_hub import hf_hub_download

    print("Downloading FiQA Sentiment...")
    csv_path = hf_hub_download(
        repo_id="pauri32/fiqa-2018",
        filename="train.csv",
        repo_type="dataset",
    )

<<<<<<< HEAD
=======
    # Read all rows
>>>>>>> aedf7f7 (feat: 67 external benchmark tests + evals dashboard UI)
    rows = []
    with open(csv_path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            rows.append(row)

    random.seed(42)
    sampled = random.sample(rows, min(500, len(rows)))

    out = GOLDEN_DIR / "fiqa_sentiment_sample.csv"

    with open(out, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["sentence", "label", "score"])
        for row in sampled:
            score = float(row.get("sentiment_score", row.get("score", 0)))
            if score < -0.1:
                label = "negative"
            elif score > 0.1:
                label = "positive"
            else:
                label = "neutral"
            sentence = row.get("sentence", row.get("text", ""))
            writer.writerow([sentence, label, round(score, 4)])

    print(f"  Wrote {len(sampled)} samples to {out.name}")


def download_financebench():
    """Download 30-QA subset of FinanceBench dataset."""
    from huggingface_hub import hf_hub_download

    print("Downloading FinanceBench...")
    jsonl_path = hf_hub_download(
        repo_id="PatronusAI/financebench",
        filename="financebench_merged.jsonl",
        repo_type="dataset",
    )

    all_rows = []
    with open(jsonl_path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                all_rows.append(json.loads(line))

    random.seed(42)
    sampled = random.sample(all_rows, min(30, len(all_rows)))

    out = GOLDEN_DIR / "financebench_sample.json"

    records = []
    for r in sampled:
        records.append({
            "question": r.get("question", ""),
            "answer": r.get("answer", ""),
            "company": r.get("company", r.get("doc_name", "")),
            "evidence_text": r.get("evidence_text", r.get("evidence", "")),
            "answer_type": r.get("answer_type", r.get("question_type", "")),
        })

    with open(out, "w") as f:
        json.dump(records, f, indent=2)

    print(f"  Wrote {len(records)} QA pairs to {out.name}")


def main():
    GOLDEN_DIR.mkdir(parents=True, exist_ok=True)
    print(f"Output directory: {GOLDEN_DIR}\n")

    for fn in [download_financial_phrasebank, download_fiqa_sentiment, download_financebench]:
        try:
            fn()
        except Exception as e:
            print(f"  ERROR: {e}")
            import traceback; traceback.print_exc()
            print("  Skipping...\n")

    print("\nDone!")


if __name__ == "__main__":
    main()
