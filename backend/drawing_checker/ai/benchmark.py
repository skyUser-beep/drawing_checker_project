"""Measure OCR / parsing quality on labelled reference drawings.

Usage:
    python -m drawing_checker.ai.benchmark benchmarks/reference_drawings
    python -m drawing_checker.ai.benchmark benchmarks/reference_drawings --json results.json \
        --min-text-recall 0.6 --min-dimension-recall 0.3

The folder holds images plus ``ground_truth.json`` (see the shipped example). For every image it
reports:
    * text recall            - labelled keywords found anywhere in the raw OCR text (measured before
                               the image-validation gate, so it isolates OCR quality)
    * title-block accuracy   - expected fields found with a value containing the expected text,
                               and genuinely absent fields correctly reported as missing
    * dimension recall       - expected numeric values found among parsed dimension candidates
    * rule expectations      - finding codes that must (not) appear (only evaluated when the image
                               passes the image-validation gate, otherwise rules do not run)
    * validation             - whether the image-validation gate confirmed it as a drawing
Use it as a regression test after changing OCR passes, parsers or rules. It measures a *small*
labelled set; it is not evidence of accuracy on your own drawings - add your own labelled files.
"""

import argparse
import json
import os
import re
import sys

from ..engine import load_config, verify
from ..pdf_input import extract_image
from .ocr_engine import recognize_text


def _norm(text):
    return re.sub(r"[^a-z0-9.\-]", "", text.lower())


def _recall(found, total):
    return found / total if total else None


def evaluate_image(path, truth, cfg):
    """Return a metrics dict for one image."""
    from PIL import Image

    # OCR quality is measured on the raw OCR output. The pipeline itself withholds OCR text for
    # images that are not confirmed as drawings, so it cannot be used for this metric.
    with Image.open(path) as source:
        raw_blob = _norm(" ".join(t.text for t in recognize_text(source.convert("RGB"))))

    data = extract_image(path)
    data, findings, _ = verify(path, truth.get("category", "default"), cfg, data=data)
    validation = next((n.split(":", 1)[1].strip().split()[0] for n in data.notes
                       if n.startswith("Image validation:")), "not_checked")
    gated = validation != "likely_drawing"

    keywords = truth.get("text_keywords", [])
    kw_hit = [k for k in keywords if _norm(k) in raw_blob]

    # Title block, dimensions and rule findings only exist for images that pass the gate, so they
    # are evaluated only then; a gated image must not "pass" because nothing was produced.
    expected_tb = {} if gated else truth.get("title_block", {})
    tb_ok = {k: _norm(v) in _norm(data.title_block.get(k, "")) for k, v in expected_tb.items()}
    missing_expected = [] if gated else truth.get("title_block_missing", [])
    missing_ok = {k: not data.title_block.get(k) for k in missing_expected}

    values = [d.value for d in data.dimension_predictions]
    dim_expected = [] if gated else truth.get("dimensions", [])
    dim_hit = [v for v in dim_expected if any(abs(v - got) <= max(1e-6, abs(v) * 0.005) for got in values)]

    codes = {f.code for f in findings}
    must_flag = {} if gated else {c: c in codes for c in truth.get("must_flag", [])}
    must_not = {} if gated else {c: c not in codes for c in truth.get("must_not_flag", [])}

    return {
        "image": os.path.basename(path),
        "text_recall": _recall(len(kw_hit), len(keywords)),
        "text_missed": [k for k in keywords if k not in kw_hit],
        "title_block": {"expected_found": tb_ok, "absent_reported_missing": missing_ok,
                        "extracted": data.title_block},
        "dimension_recall": _recall(len(dim_hit), len(dim_expected)),
        "dimension_missed": [v for v in dim_expected if v not in dim_hit],
        "dimension_candidates": len(values),
        "validation": validation,
        "confirmed_as_drawing": not gated,
        "rule_expectations": {"must_flag": must_flag, "must_not_flag": must_not},
    }


def _mean(values):
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


def run_benchmark(folder, config=None):
    """Evaluate every image listed in ``ground_truth.json``."""
    with open(os.path.join(folder, "ground_truth.json"), encoding="utf-8") as fh:
        truth = json.load(fh)["images"]
    cfg = load_config(config)
    rows = [evaluate_image(os.path.join(folder, name), t, cfg) for name, t in truth.items()]
    tb_flags = [v for r in rows for v in
                list(r["title_block"]["expected_found"].values())
                + list(r["title_block"]["absent_reported_missing"].values())]
    rule_flags = [v for r in rows for v in
                  list(r["rule_expectations"]["must_flag"].values())
                  + list(r["rule_expectations"]["must_not_flag"].values())]
    summary = {
        "images": len(rows),
        "mean_text_recall": _mean([r["text_recall"] for r in rows]),
        "mean_dimension_recall": _mean([r["dimension_recall"] for r in rows]),
        "title_block_accuracy": _recall(sum(tb_flags), len(tb_flags)),
        "rule_expectations_met": _recall(sum(rule_flags), len(rule_flags)),
        "drawings_confirmed": _recall(sum(r["confirmed_as_drawing"] for r in rows), len(rows)),
    }
    return rows, summary


def _fmt(value):
    return "n/a" if value is None else f"{value:.0%}"


def main(argv=None):
    parser = argparse.ArgumentParser(description="Benchmark OCR/parsing on labelled drawings.")
    parser.add_argument("folder")
    parser.add_argument("--config", default=None)
    parser.add_argument("--json", default=None, help="write full results to this JSON file")
    parser.add_argument("--min-text-recall", type=float, default=None)
    parser.add_argument("--min-dimension-recall", type=float, default=None)
    args = parser.parse_args(argv)

    rows, summary = run_benchmark(args.folder, args.config)
    print(f"{'image':26s} {'text':>6s} {'dims':>6s}  {'validation':16s} title-block / rules")
    for r in rows:
        tb = list(r["title_block"]["expected_found"].values()) + list(r["title_block"]["absent_reported_missing"].values())
        rules = list(r["rule_expectations"]["must_flag"].values()) + list(r["rule_expectations"]["must_not_flag"].values())
        print(f"{r['image']:26s} {_fmt(r['text_recall']):>6s} {_fmt(r['dimension_recall']):>6s}  "
              f"{r['validation']:16s} title {sum(tb)}/{len(tb)}  rules {sum(rules)}/{len(rules)}"
              f"{'' if r['confirmed_as_drawing'] else ' (rules gated)'}")
        if r["text_missed"]:
            print(f"    missed keywords : {', '.join(r['text_missed'][:12])}{' ...' if len(r['text_missed']) > 12 else ''}")
        if r["dimension_missed"]:
            print(f"    missed dimensions: {r['dimension_missed']}")
    print("-" * 70)
    print(f"mean text recall {_fmt(summary['mean_text_recall'])} | mean dimension recall "
          f"{_fmt(summary['mean_dimension_recall'])} | title-block {_fmt(summary['title_block_accuracy'])} | "
          f"rule expectations {_fmt(summary['rule_expectations_met'])} | confirmed as drawing "
          f"{_fmt(summary['drawings_confirmed'])}")
    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump({"summary": summary, "images": rows}, fh, indent=2, ensure_ascii=False)
    failed = []
    if args.min_text_recall is not None and (summary["mean_text_recall"] or 0) < args.min_text_recall:
        failed.append("text recall")
    if args.min_dimension_recall is not None and (summary["mean_dimension_recall"] or 0) < args.min_dimension_recall:
        failed.append("dimension recall")
    if failed:
        print("FAILED thresholds:", ", ".join(failed))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
