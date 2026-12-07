"""Run v1 (baseline) and v2 on sample answers and compare what a brand/model matcher would see.

    python run_demo.py            # prints a per-answer diff and summary
    python run_demo.py --csv out.csv
"""
import argparse
import csv
import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "src"))
from citation_cleaner import prepare_v1, prepare_v2, strip_citations_v2  # noqa: E402

MODELS = ["nova fold 3", "nova duo", "orbit flip"]          # toy keyword list
SAMPLE = Path(__file__).parent / "sample_data" / "answers.jsonl"


def models_in(text: str) -> set[str]:
    text = " ".join(text.split())                          # removed links leave double spaces
    return {m for m in MODELS if re.search(rf"(?<!\w){re.escape(m)}(?!\w)", text)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", help="write link-level trace to this CSV")
    args = ap.parse_args()

    rows = [json.loads(line) for line in SAMPLE.read_text(encoding="utf-8").splitlines() if line.strip()]
    decisions, gained, lost, links = Counter(), 0, 0, []

    for r in rows:
        trace = []
        strip_citations_v2(r["text"], trace)
        m1, m2 = models_in(prepare_v1(r["text"])), models_in(prepare_v2(r["text"]))
        gained += bool(m2 - m1)
        lost += bool(m1 - m2)
        for t in trace:
            decisions[t.decision] += 1
            links.append({"id": r["id"], "platform": r["platform"], **t.__dict__})
        print(f"#{r['id']} [{r['platform']}]")
        print(f"  v1 models: {sorted(m1) or '-'}")
        print(f"  v2 models: {sorted(m2) or '-'}")
        for t in trace:
            print(f"    {t.decision:8} L={t.left:10} R={t.right:9} U={t.url_kind:8} {t.display[:50]!r}")

    total = sum(decisions.values())
    print("\n=== summary ===")
    print(f"answers: {len(rows)}  links: {total}")
    print(f"citation removed: {decisions['citation']}  inline kept: {decisions['inline']}")
    print(f"answers where v2 finds a model v1 missed: {gained}")
    print(f"answers where v1 found a model v2 drops: {lost}  (v1 leaking source titles)")

    if args.csv:
        with open(args.csv, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(links[0]))
            w.writeheader()
            w.writerows(links)
        print(f"trace written to {args.csv}")


if __name__ == "__main__":
    main()
