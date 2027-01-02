"""Build cases.json from the engineers' labels.csv:  python scripts/make_real_suite.py benchmarks/real

labels.csv columns: file,category,expected,other_mistakes
expected = checker codes separated by spaces; leave empty for a correct drawing.
"""
import csv
import json
import sys
from pathlib import Path

# Only these codes are scored. Add or remove to match what your engineers mark.
SCORED = ("R001 R002 R003 R004 R005 R007 R008 G001 G002 G003 G004 G019 "
          "D001 D002 D003 D004 D005 D006 T001 T002 T003 T004 T005 M001 M002 M003 M004").split()

folder = Path(sys.argv[1])
cases, problems, other = [], [], 0
with open(folder / "labels.csv", newline="", encoding="utf-8-sig") as handle:
    for row in csv.DictReader(handle):
        name = row["file"].strip()
        expected = row["expected"].upper().split()
        if not (folder / name).is_file():
            problems.append(f"file not found: {name}")
        problems += [f"{name}: unscored code {c}" for c in expected if c not in SCORED]
        other += bool((row.get("other_mistakes") or "").strip())
        cases.append({"file": name, "category": row["category"].strip().lower(), "expected": expected})
if problems:
    sys.exit("\n".join(problems))
(folder / "cases.json").write_text(
    json.dumps({"synthetic": False, "scored_codes": SCORED, "cases": cases}, indent=2), encoding="utf-8")
print(f"{len(cases)} cases written; {other} drawings have mistakes with no checker code")
