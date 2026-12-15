"""The seed script lays reference drawings out for the image-classifier dataset tools."""
import csv
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
pytest.importorskip("PIL")


def load_script():
    spec = importlib.util.spec_from_file_location("seed_classifier_dataset", ROOT / "scripts" / "seed_classifier_dataset.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.skipif(not (ROOT / "benchmarks" / "reference_drawings").is_dir(), reason="reference drawings missing")
def test_seed_script_creates_engineering_folders_and_groups_and_is_idempotent(tmp_path, capsys):
    script = load_script()
    script.main(["--dataset", str(tmp_path / "ds")])
    script.main(["--dataset", str(tmp_path / "ds")])          # second run adds nothing
    rows = list(csv.DictReader((tmp_path / "ds" / "groups.csv").open(encoding="utf-8")))
    assert len(rows) == 4 and len({r["group"] for r in rows}) == 4
    for row in rows:
        assert (tmp_path / "ds" / row["image"]).is_file() and row["image"].startswith("engineering/")
    assert not any((tmp_path / "ds" / "not_engineering").iterdir())      # negatives must come from the user
