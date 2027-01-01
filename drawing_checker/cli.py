"""Run drawing checks and manage reports, history, and interfaces."""
import argparse, glob, os, sys
from .engine import load_config, verify, SUPPORTED
from .report import write_report
from .history import HistoryDB
from .extractor import extract
from .sample import make_sample
from .export import to_json, to_csv
from .check_outcomes import collect_check_outcomes
from pathlib import Path


def _check_one(path, category, cfg, db, out_html, out_json=None, image_kind="drawing",
               previous=None, out_pdf=None):
    """Verify one drawing and write its HTML and optional JSON / PDF reports."""
    with collect_check_outcomes() as outcome_collector:
        data, findings, n = verify(
            path, category, cfg, db, image_kind=image_kind, previous=previous
        )
    check_outcomes = outcome_collector.build(data, findings, cfg, category)
    write_report(
        out_html, path, data, findings, n, category,
        check_outcomes=check_outcomes,
        history_matches=data.history_matches,
    )
    if out_json:
        to_json(out_json, data, findings, category)
    if out_pdf:
        from .report import build_preview
        from .report_pdf import build_pdf
        build_pdf(out_pdf, title=os.path.basename(path), category=category,
                  findings=[f.to_dict() for f in findings], preview=build_preview(data, findings),
                  title_block=data.title_block, units=data.units, source_type=data.source,
                  check_outcomes=check_outcomes,
                  history_matches=data.history_matches)
    return data, findings, n


def main(argv=None):
    """Parse command-line options and run the requested operation."""
    p = argparse.ArgumentParser(prog="drawing_checker",
                                description="AI-assisted mechanical drawing verification")
    sub = p.add_subparsers(dest="cmd", required=True)
    cats = "bracket | plate | shaft | gear | frame | default"

    c = sub.add_parser("check", help="verify one drawing (.dxf, .dwg, .pdf)")
    c.add_argument("file"); c.add_argument("--category", default="default", help=cats)
    c.add_argument("--out", default="report.html"); c.add_argument("--json", default=None)
    c.add_argument("--db", default=None, help="history database for similar-part comparison")
    c.add_argument("--config", default=None)
    c.add_argument(
        "--image-kind",
        choices=("drawing", "cad_inspection"),
        default="drawing",
        help="route raster input to standard drawing or CAD inspection review",
    )
    c.add_argument("--previous", default=None,
                   help="earlier revision to compare with: a DXF file, or saved:<drawing id> (needs --db)")
    c.add_argument("--pdf", default=None, help="also write the report as a PDF")

    cmp_ = sub.add_parser("compare", help="list what changed between two revisions of a DXF drawing")
    cmp_.add_argument("old"); cmp_.add_argument("new")
    cmp_.add_argument("--category", default="default", help=cats)
    cmp_.add_argument("--out", default=None, help="optional HTML report of the changes")
    cmp_.add_argument("--json", default=None); cmp_.add_argument("--config", default=None)

    sr = sub.add_parser("save-revision", help="store a drawing's revision in the history DB for later comparison")
    sr.add_argument("file"); sr.add_argument("--id", required=True)
    sr.add_argument("--db", default="history.db"); sr.add_argument("--config", default=None)

    ev = sub.add_parser("evaluate", help="precision / recall of the checks on a labelled DXF suite")
    ev.add_argument("suite", help="folder with cases.json (see scripts/make_dxf_suite.py)")
    ev.add_argument("--json", default=None); ev.add_argument("--config", default=None)

    ac = sub.add_parser("acceptance", help="how often engineers accepted each finding code (from the review DB)")
    ac.add_argument("--reviews-db", default="data/reviews.db")

    b = sub.add_parser("batch", help="verify every drawing in a folder")
    b.add_argument("folder"); b.add_argument("--category", default="default", help=cats)
    b.add_argument("--out-dir", default="reports"); b.add_argument("--db", default=None)
    b.add_argument("--config", default=None)
    b.add_argument(
        "--image-kind",
        choices=("drawing", "cad_inspection"),
        default="drawing",
        help="route raster inputs to standard drawing or CAD inspection review",
    )

    a = sub.add_parser("add-approved", help="add an approved drawing to the history DB")
    a.add_argument("file"); a.add_argument("--id", required=True)
    a.add_argument("--category", required=True); a.add_argument("--db", default="history.db")
    a.add_argument("--config", default=None)

    af = sub.add_parser("add-folder", help="add all DXF files of a folder as approved drawings")
    af.add_argument("folder"); af.add_argument("--category", required=True)
    af.add_argument("--db", default="history.db"); af.add_argument("--config", default=None)

    s = sub.add_parser("make-sample", help="create demo DXF files")
    s.add_argument("--dir", default="samples")

    w = sub.add_parser("web", help="start the web app (http://127.0.0.1:8000): React UI when built, else classic pages")
    w.add_argument("--host", default="127.0.0.1"); w.add_argument("--port", type=int, default=8000)
    w.add_argument("--classic", action="store_true", help="force the original server-rendered pages")

    sub.add_parser("gui", help="start the desktop app (needs PySide6)")

    args = p.parse_args(argv)
    try:
        # Commands share the same engine and output helpers where possible;
        # this keeps batch and single-file checks consistent.
        if args.cmd == "make-sample":
            os.makedirs(args.dir, exist_ok=True)
            make_sample(f"{args.dir}/bad.dxf", good=False)
            make_sample(f"{args.dir}/good.dxf", good=True)
            for i in range(1, 5):
                make_sample(f"{args.dir}/approved_{i}.dxf", good=True, hole=10, drawing_no=f"BRK-00{i}")
            print("Samples created in", args.dir)

        elif args.cmd == "add-approved":
            cfg = load_config(args.config)
            HistoryDB(args.db).add(args.id, args.category, extract(args.file, cfg["outline_layers"]), cfg=cfg,)
            print(f"Added {args.id} to {args.db}")

        elif args.cmd == "add-folder":
            cfg = load_config(args.config)
            db, n = HistoryDB(args.db), 0
            for f in sorted(glob.glob(os.path.join(args.folder, "*.dxf"))):
                db.add(os.path.splitext(os.path.basename(f))[0], args.category,
                       extract(f, cfg["outline_layers"]), cfg=cfg,); n += 1
            print(f"Added {n} drawings to {args.db}")

        elif args.cmd == "check":
            cfg = load_config(args.config)
            data, findings, n = _check_one(
                args.file,
                args.category,
                cfg,
                args.db,
                args.out,
                args.json,
                image_kind=args.image_kind,
                previous=args.previous,
                out_pdf=args.pdf,
            )
            for i, f in enumerate(findings, 1):
                print(f"#{i} [{f.severity}] {f.code} {f.title}: {f.message}")
            print(f"\nReport: {args.out}  ({len(findings)} findings)")
            if args.pdf:
                print(f"PDF:    {args.pdf}")

        elif args.cmd == "compare":
            from .revision import compare_revisions, features_from_path, revision_features
            cfg = load_config(args.config)
            old, new_data = features_from_path(args.old, cfg), extract(args.new, cfg["outline_layers"])
            findings = compare_revisions(old, revision_features(new_data), cfg)
            for i, f in enumerate(findings, 1):
                print(f"#{i} [{f.severity}] {f.code} {f.title}: {f.message}")
            if args.out:
                write_report(args.out, args.new, new_data, findings, 0, args.category)
                print(f"\nReport: {args.out}")
            if args.json:
                to_json(args.json, new_data, findings, args.category)

        elif args.cmd == "save-revision":
            from .revision import revision_features
            cfg = load_config(args.config)
            features = revision_features(extract(args.file, cfg["outline_layers"]))
            revision = features["title_block"].get("revision") or "unlabelled"
            history = HistoryDB(args.db)
            try:
                saved = history.save_revision(args.id, revision, features)
            finally:
                history.close()
            if saved:
                print(f"Saved revision '{revision}' of {args.id} in {args.db}")
            else:
                print(
                    f"Revision '{revision}' of {args.id} already exists unchanged "
                    f"in {args.db}"
                )

        elif args.cmd == "evaluate":
            from .evaluation import evaluate_suite
            rows, summary = evaluate_suite(args.suite, load_config(args.config))
            for r in rows:
                print(("OK   " if r["ok"] else "FAIL ") + f"{r['file']:38s} expected={r['expected']} got={r['got']}")
            pct = lambda v: "n/a" if v is None else f"{v:.0%}"
            print(f"\n{summary['cases_correct']}/{summary['cases']} cases exactly right | precision "
                  f"{pct(summary['precision'])} | recall {pct(summary['recall'])} | false-positive rate on clean "
                  f"drawings {pct(summary['clean_false_positive_rate'])}")
            if summary["synthetic"]:
                print("NOTE: this suite is synthetic. It shows the checks work; it does not measure accuracy on "
                      "your real drawings.")
            if args.json:
                import json
                with open(args.json, "w", encoding="utf-8") as handle:
                    json.dump({"summary": summary, "cases": rows}, handle, indent=2)

        elif args.cmd == "acceptance":
            from .evaluation import acceptance_stats
            rows = acceptance_stats(args.reviews_db)
            if not rows:
                print("No reviewed findings yet.")
            for r in rows:
                rate = "n/a" if r["acceptance_rate"] is None else f"{r['acceptance_rate']:.0%}"
                print(f"{r['code']:7s} reviewed={r['reviewed']:3d}  accepted+corrected="
                      f"{r['accepted'] + r['corrected']:3d}  rejected+N/A={r['rejected'] + r['not_applicable']:3d}"
                      f"  acceptance={rate}")

        elif args.cmd == "batch":
            cfg = load_config(args.config)
            os.makedirs(args.out_dir, exist_ok=True)
            root = Path(args.folder).resolve()
            files = sorted(
                p for p in root.rglob("*")
                if p.is_file() and p.suffix.lower() in SUPPORTED
            )
            if not files:
                raise SystemExit(f"No .dxf/.dwg/.pdf files found in {args.folder}")
            rows = []
            used_report_bases = set()
            for f in files:
                relative = Path(f).relative_to(root)
                report_base = Path(args.out_dir) / relative.with_suffix("")
                base_key = str(report_base).casefold()
                if base_key in used_report_bases:
                    collision_base = report_base
                    extension = relative.suffix.lstrip(".").lower() or "drawing"
                    report_base = collision_base.with_name(
                        f"{collision_base.name}.{extension}"
                    )
                    collision_index = 2
                    while str(report_base).casefold() in used_report_bases:
                        report_base = collision_base.with_name(
                            f"{collision_base.name}.{extension}.{collision_index}"
                        )
                        collision_index += 1
                used_report_bases.add(str(report_base).casefold())
                os.makedirs(report_base.parent, exist_ok=True)
                try:
                    _, fs, _ = _check_one(str(f), args.category, cfg, args.db,
                                          str(report_base) + ".html",
                                          str(report_base) + ".json",
                                          image_kind=args.image_kind)
                    cnt = lambda s: sum(x.severity == s for x in fs)
                    rows.append({"file": str(relative), "category": args.category,
                                 "errors": cnt("ERROR"), "warnings": cnt("WARNING"),
                                 "suggestions": cnt("SUGGESTION"),
                                 "result": "REVIEW" if cnt("ERROR") else ("CHECK" if cnt("WARNING") else "OK")})
                except Exception as ex:
                    rows.append({"file": str(relative), "category": args.category, "errors": "",
                                 "warnings": "", "suggestions": "", "result": f"FAILED: {ex}"})
                print(rows[-1])
            to_csv(os.path.join(args.out_dir, "summary.csv"), rows)
            print(f"\nSummary: {os.path.join(args.out_dir, 'summary.csv')}")

        elif args.cmd == "web":
            if args.classic:
                from .webapp import serve
            else:
                from .api import serve        # React + JSON API (falls back to classic if not built)
            serve(args.host, args.port)

        elif args.cmd == "gui":
            from .gui import run_gui
            run_gui()
    except (FileNotFoundError, ValueError, RuntimeError) as e:
        raise SystemExit(f"Error: {e}")


if __name__ == "__main__":
    main()