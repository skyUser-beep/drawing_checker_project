"""Run drawing checks and manage reports, history, and interfaces."""
import argparse, glob, os, sys
from .engine import load_config, verify, SUPPORTED
from .report import write_report
from .history import HistoryDB
from .extractor import extract
from .sample import make_sample
from .export import to_json, to_csv


def _check_one(path, category, cfg, db, out_html, out_json=None, image_kind="drawing"):
    """Verify one drawing and write its HTML and optional JSON reports."""
    data, findings, n = verify(path, category, cfg, db, image_kind=image_kind)
    write_report(out_html, path, data, findings, n, category)
    if out_json:
        to_json(out_json, data, findings, category)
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
            HistoryDB(args.db).add(args.id, args.category, extract(args.file, cfg["outline_layers"]))
            print(f"Added {args.id} to {args.db}")

        elif args.cmd == "add-folder":
            cfg = load_config(args.config)
            db, n = HistoryDB(args.db), 0
            for f in sorted(glob.glob(os.path.join(args.folder, "*.dxf"))):
                db.add(os.path.splitext(os.path.basename(f))[0], args.category,
                       extract(f, cfg["outline_layers"])); n += 1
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
            )
            for i, f in enumerate(findings, 1):
                print(f"#{i} [{f.severity}] {f.code} {f.title}: {f.message}")
            print(f"\nReport: {args.out}  ({len(findings)} findings)")

        elif args.cmd == "batch":
            cfg = load_config(args.config)
            os.makedirs(args.out_dir, exist_ok=True)
            files = sorted(f for f in glob.glob(os.path.join(args.folder, "*"))
                           if f.lower().endswith(SUPPORTED))
            if not files:
                raise SystemExit(f"No .dxf/.dwg/.pdf files found in {args.folder}")
            rows = []
            for f in files:
                base = os.path.splitext(os.path.basename(f))[0]
                try:
                    _, fs, _ = _check_one(f, args.category, cfg, args.db,
                                          os.path.join(args.out_dir, base + ".html"),
                                          os.path.join(args.out_dir, base + ".json"),
                                          image_kind=args.image_kind)
                    cnt = lambda s: sum(x.severity == s for x in fs)
                    rows.append({"file": os.path.basename(f), "category": args.category,
                                 "errors": cnt("ERROR"), "warnings": cnt("WARNING"),
                                 "suggestions": cnt("SUGGESTION"),
                                 "result": "REVIEW" if cnt("ERROR") else ("CHECK" if cnt("WARNING") else "OK")})
                except Exception as ex:
                    rows.append({"file": os.path.basename(f), "category": args.category, "errors": "",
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
