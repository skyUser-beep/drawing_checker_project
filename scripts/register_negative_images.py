import csv
from pathlib import Path

root = Path("data/classifier_dataset")
negative_dir = root / "not_engineering"
groups_file = root / "groups.csv"

extensions = {
    ".jpg", ".jpeg", ".png",
    ".bmp", ".tif", ".tiff", ".webp"
}

groups_file.parent.mkdir(parents=True, exist_ok=True)

if not groups_file.exists():
    groups_file.write_text("image,group\n", encoding="utf-8")

with groups_file.open(
    "r", newline="", encoding="utf-8"
) as file:
    reader = csv.DictReader(file)
    existing = {
        row["image"]
        for row in reader
        if row.get("image")
    }

added = 0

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
            continue

        group = "negative_" + relative.rsplit(".", 1)[0]
        group = group.replace("/", "_").replace("\\", "_")

        writer.writerow([relative, group])
        added += 1

print(f"New negative image records added: {added}")