"""Copy labelled reference drawings into the image-classifier dataset layout.

    python scripts/seed_classifier_dataset.py --dataset C:\\drawing_dataset

Creates ``engineering/<category>/`` copies of the images in ``benchmarks/reference_drawings`` and a
``groups.csv`` row for each (every image is its own source group). It deliberately adds NO
``not_engineering`` images: you must add real negatives yourself (photographs, screenshots,
documents, text-only images, charts) and give each independent source its own group id.

Next steps (see README, "Local engineering-drawing image classifier"):
    python -m drawing_checker.ai.image_classification_dataset validate C:\\drawing_dataset
    python -m drawing_checker.ai.image_classification_dataset split C:\\drawing_dataset --output C:\\drawing_dataset\\splits
    python -m drawing_checker.ai.train_image_classifier --dataset C:\\drawing_dataset --splits C:\\drawing_dataset\\splits\\splits.json
"""
import argparse
import csv
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))          # lets `python scripts/...` find the drawing_checker package

from drawing_checker.ai.image_classification_dataset import initialize_dataset  # noqa: E402


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dataset", required=True, help="dataset root to create or extend")
    parser.add_argument("--source", default=str(ROOT / "benchmarks" / "reference_drawings"))
    args = parser.parse_args(argv)

    source, root = Path(args.source), initialize_dataset(args.dataset)
    truth = json.loads((source / "ground_truth.json").read_text(encoding="utf-8"))["images"]
    groups_path = root / "groups.csv"
    known = {row["image"] for row in csv.DictReader(groups_path.open(encoding="utf-8"))}
    added = 0
    with groups_path.open("a", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        for name, info in truth.items():
            category = info.get("category", "other")
            relative = f"engineering/{category}/{name}"
            if relative in known:
                continue
            target = root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source / name, target)
            writer.writerow([relative, Path(name).stem])
            added += 1
    print(f"Added {added} engineering image(s) to {root}")
    print("The dataset has NO not_engineering images yet: add real negatives before validating or training.")


if __name__ == "__main__":
    main()
