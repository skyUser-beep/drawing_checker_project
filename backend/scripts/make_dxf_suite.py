"""Create the synthetic DXF evaluation suite:  python scripts/make_dxf_suite.py --out benchmarks/dxf_suite"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from drawing_checker.eval_suite import make_suite  # noqa: E402

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="benchmarks/dxf_suite")
    cases = make_suite(parser.parse_args().out)
    print(f"Wrote {len(cases)} DXF cases and cases.json")
