
import csv
from pathlib import Path

# Always use the project root, regardless of current directory
project_root = Path(__file__).resolve().parent.parent

root = project_root / "data" / "classifier_dataset"
negative_dir = root / "not_engineering"
groups_file = root / "groups.csv"

extensions = {
    ".jpg", ".jpeg", ".png",
    ".bmp", ".tif", ".tiff", ".webp"
}

if not negative_dir.exists():
    raise FileNotFoundError(
        f"Negative image folder not found: {negative_dir}"
    )

groups_file.parent.mkdir(parents=True, exist_ok=True)

if not groups_file.exists():
    with groups_file.open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(["image", "group"])

# Read existing records
existing = set()

with groups_file.open(
    "r", newline="", encoding="utf-8-sig"
) as file:
    reader = csv.DictReader(file)

    if not reader.fieldnames or not {"image", "group"}.issubset(reader.fieldnames):
        raise ValueError(
            "Invalid groups.csv header. Expected: image,group"
        )

    for row in reader:
        image = (row.get("image") or "").strip().replace("\\", "/")
        if image:
            existing.add(image)

added = 0
skipped = 0

with groups_file.open(
    "a", newline="", encoding="utf-8"
) as file:

    writer = csv.writer(file)

    for image in sorted(negative_dir.rglob("*")):
        if not image.is_file():
            continue

        if image.suffix.lower() not in extensions:
            continue

        relative = image.relative_to(root).as_posix()

        if relative in existing:
            skipped += 1
            continue

        group = "negative_" + relative.rsplit(".", 1)[0]
        group = group.replace("/", "_").replace("\\", "_")

        writer.writerow([relative, group])

        # Important: update set immediately
        existing.add(relative)
        added += 1

print(f"New negative image records added: {added}")
print(f"Existing images skipped: {skipped}")
