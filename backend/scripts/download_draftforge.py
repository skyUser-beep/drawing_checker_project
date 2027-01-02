
from pathlib import Path
from io import BytesIO
import csv
import re

from datasets import load_dataset
from PIL import Image

# Project dataset folders
ROOT = Path("data/classifier_dataset")
OUTPUT = ROOT / "engineering" / "draftforge"
GROUPS_FILE = ROOT / "groups.csv"

MAX_IMAGES = 500

OUTPUT.mkdir(parents=True, exist_ok=True)
ROOT.mkdir(parents=True, exist_ok=True)

# Load existing image records to avoid duplicates
if GROUPS_FILE.exists():
    with GROUPS_FILE.open(
        "r", newline="", encoding="utf-8"
    ) as f:
        existing_rows = list(csv.DictReader(f))
else:
    existing_rows = []

existing = {
    row["image"] for row in existing_rows if row.get("image")
}

print("Connecting to DraftForge dataset...")

dataset = load_dataset(
    "dattasid/draftforge-cad-engineering-drawings",
    "all",
    split="train",
    streaming=True,
)

downloaded = 0
skipped = 0

with GROUPS_FILE.open(
    "a", newline="", encoding="utf-8"
) as f:

    writer = csv.writer(f)

    if not GROUPS_FILE.exists() or GROUPS_FILE.stat().st_size == 0:
        writer.writerow(["image", "group"])

    for row in dataset:

        # Do not use the dataset's official test samples
        if row.get("split") != "train":
            continue

        image_id = str(row["id"])
        part_id = str(row["part_id"])

        safe_id = re.sub(r"[^A-Za-z0-9_-]", "_", image_id)

        filename = safe_id + ".png"
        destination = OUTPUT / filename

        relative_path = destination.relative_to(ROOT).as_posix()

        if relative_path in existing:
            skipped += 1
            continue

        image = row["image"]

        if not hasattr(image, "save"):
            if isinstance(image, dict) and image.get("bytes"):
                image = Image.open(BytesIO(image["bytes"]))
            else:
                raise ValueError(f"Cannot decode image: {image_id}")

        image.convert("RGB").save(destination, format="PNG")

        # Keep drawings of the same part in the same split group
        group_id = "draftforge_" + part_id

        writer.writerow([relative_path, group_id])

        existing.add(relative_path)
        downloaded += 1

        print(f"Downloaded {downloaded}/{MAX_IMAGES}: {filename}")

        if downloaded >= MAX_IMAGES:
            break

print("\nDownload completed!")
print("New images:", downloaded)
print("Already registered:", skipped)
print("Destination:", OUTPUT)
