"""Measure the checks: precision / recall on a labelled suite, and how often engineers accept findings.

``evaluate_suite``   runs every case in ``cases.json`` and compares the finding codes with the expected
                     codes, per code and overall, plus the false-positive rate on clean drawings.
``acceptance_stats`` reads the review database and reports, per finding code, how many reviewed findings
                     engineers accepted or corrected (useful) versus rejected or marked not applicable (noise).
"""
import json
import os
import sqlite3
from collections import defaultdict

from .engine import load_config, verify


def evaluate_suite(folder, cfg=None):
    """Return ``(rows, summary)``. Only codes listed in ``scored_codes`` are counted."""
    with open(os.path.join(folder, "cases.json"), encoding="utf-8") as handle:
        suite = json.load(handle)
    scored = set(suite["scored_codes"])
    cfg = cfg or load_config()
    per_code = defaultdict(lambda: {"tp": 0, "fp": 0, "fn": 0})
    rows, clean_total, clean_flagged = [], 0, 0
    for case in suite["cases"]:
        _, findings, _ = verify(os.path.join(folder, case["file"]), case.get("category", "default"), cfg)
        got = {f.code for f in findings} & scored
        expected = set(case["expected"]) & scored
        for code in got | expected:
            key = "tp" if code in got and code in expected else "fp" if code in got else "fn"
            per_code[code][key] += 1
        if not expected:
            clean_total += 1
            clean_flagged += bool(got)
        rows.append({"file": case["file"], "expected": sorted(expected), "got": sorted(got),
                     "ok": got == expected})
    tp = sum(v["tp"] for v in per_code.values())
    fp = sum(v["fp"] for v in per_code.values())
    fn = sum(v["fn"] for v in per_code.values())
    summary = {
        "cases": len(rows),
        "cases_correct": sum(r["ok"] for r in rows),
        "precision": tp / (tp + fp) if tp + fp else None,
        "recall": tp / (tp + fn) if tp + fn else None,
        "clean_false_positive_rate": clean_flagged / clean_total if clean_total else None,
        "per_code": {c: dict(v) for c, v in sorted(per_code.items())},
        "synthetic": bool(suite.get("synthetic")),
    }
    return rows, summary

def acceptance_stats(reviews_db, user_id):
    """Return acceptance statistics for one account only."""
    if not os.path.isfile(reviews_db):
        return []

    con = sqlite3.connect(reviews_db)
    try:
        counts = defaultdict(lambda: {
            "accepted": 0,
            "corrected": 0,
            "rejected": 0,
            "not_applicable": 0,
            "open": 0,
        })

        for (payload,) in con.execute(
            "SELECT findings FROM runs WHERE user_id = ?",
            (user_id,),
        ):
            for finding in json.loads(payload):
                status = finding.get("status", "open")
                if status in counts[finding["code"]]:
                    counts[finding["code"]][status] += 1
    finally:
        con.close()

    rows = []
    for code, c in sorted(counts.items()):
        reviewed = (
            c["accepted"] + c["corrected"]
            + c["rejected"] + c["not_applicable"]
        )
        kept = c["accepted"] + c["corrected"]

        rows.append({
            "code": code,
            "reviewed": reviewed,
            "open": c["open"],
            "accepted": c["accepted"],
            "corrected": c["corrected"],
            "rejected": c["rejected"],
            "not_applicable": c["not_applicable"],
            "acceptance_rate": kept / reviewed if reviewed else None,
        })

    return rows
