"""Prepare and load locally annotated drawing-detection datasets."""

import csv
import json
import random
from pathlib import Path

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png"}
DEFAULT_CLASSES = [
    "linear_dimension",
    "diameter_symbol",
    "radius_symbol",
    "angular_dimension",
    "arrow",
    "dimension_line",
    "extension_line",
    "center_line",
    "circle_or_hole",
    "slot",
    "rectangle",
    "gdt_frame",
]


def initialize_dataset(root, classes=None):
    """Create dataset folders and an ordered class list."""
    root = Path(root)
    (root / "images").mkdir(parents=True, exist_ok=True)
    (root / "labels").mkdir(parents=True, exist_ok=True)
    class_file = root / "classes.txt"
    if not class_file.exists():
        class_file.write_text(
            "\n".join(classes or DEFAULT_CLASSES) + "\n", encoding="utf-8"
        )
    return root


def read_classes(root):
    """Read and validate the ordered class names used by YOLO labels."""
    path = Path(root) / "classes.txt"
    if not path.is_file():
        raise ValueError(f"Dataset class list not found: {path}")
    classes = [line.strip() for line in path.read_text(encoding="utf-8").splitlines()]
    classes = [name for name in classes if name]
    if not classes:
        raise ValueError("Dataset class list is empty.")
    if len(set(classes)) != len(classes):
        raise ValueError("Dataset class names must be unique.")
    return classes


def _read_label_file(path, class_count):
    """Parse normalized boxes and reject invalid class IDs or coordinates."""
    labels = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        fields = line.split()
        if len(fields) != 5:
            raise ValueError(f"{path}:{line_number}: expected class x_center y_center width height.")
        try:
            class_id = int(fields[0])
            box = [float(value) for value in fields[1:]]
        except ValueError as exc:
            raise ValueError(f"{path}:{line_number}: labels must be numeric.") from exc
        if not 0 <= class_id < class_count:
            raise ValueError(f"{path}:{line_number}: class id {class_id} is out of range.")
        x_center, y_center, width, height = box
        if not all(0 <= value <= 1 for value in box) or width <= 0 or height <= 0:
            raise ValueError(f"{path}:{line_number}: normalized boxes must be in [0, 1] with positive size.")
        if x_center - width / 2 < 0 or x_center + width / 2 > 1:
            raise ValueError(f"{path}:{line_number}: box extends outside the image.")
        if y_center - height / 2 < 0 or y_center + height / 2 > 1:
            raise ValueError(f"{path}:{line_number}: box extends outside the image.")
        labels.append((class_id, x_center, y_center, width, height))
    return labels


def validate_dataset(root):
    """Validate image files, YOLO labels, and annotation coverage."""
    from PIL import Image

    root = Path(root)
    classes = read_classes(root)
    image_dir, label_dir = root / "images", root / "labels"

    if not image_dir.is_dir() or not label_dir.is_dir():
        raise ValueError("Dataset must contain images/ and labels/ directories.")

    images = sorted(
        p for p in image_dir.rglob("*")
        if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS
    )
    if not images:
        raise ValueError(f"No JPG/JPEG/PNG images found in {image_dir}.")

    records = []
    expected_labels = set()
    class_counts = {name: 0 for name in classes}
    empty_annotations = []

    for image_path in images:
        relative = image_path.relative_to(image_dir)
        label_path = (label_dir / relative).with_suffix(".txt")
        expected_labels.add(label_path.resolve())

        if not label_path.is_file():
            raise ValueError(
                f"Missing annotation file for {image_path}: {label_path}"
            )

        try:
            with Image.open(image_path) as image:
                image.verify()
        except Exception as exc:
            raise ValueError(f"Corrupt or unreadable image: {image_path}") from exc

        labels = _read_label_file(label_path, len(classes))
        if not labels:
            empty_annotations.append(relative.as_posix())

        for label in labels:
            class_counts[classes[label[0]]] += 1

        records.append(image_path.relative_to(root).as_posix())

    orphan_labels = sorted(
        p for p in label_dir.rglob("*.txt")
        if p.resolve() not in expected_labels
    )
    if orphan_labels:
        raise ValueError(
            "Annotation files without matching images: "
            + ", ".join(str(p) for p in orphan_labels[:10])
        )

    return {
        "classes": classes,
        "images": records,
        "image_count": len(records),
        "annotation_count": sum(class_counts.values()),
        "class_counts": class_counts,
        "empty_annotations": empty_annotations,
    }


def split_dataset(root, output, ratios=(0.7, 0.15, 0.15), seed=42):
    """Create a reproducible train, validation, and test split manifest."""
    if len(ratios) != 3 or any(ratio <= 0 for ratio in ratios):
        raise ValueError("Provide positive train, validation, and test ratios.")
    if abs(sum(ratios) - 1.0) > 1e-6:
        raise ValueError("Train, validation, and test ratios must sum to 1.")
    dataset = validate_dataset(root)
    images = list(dataset["images"])
    groups_file = Path(root) / "groups.csv"
    if groups_file.is_file():
        # Group related sheets before assigning splits so a drawing cannot
        # appear in both training and held-out evaluation data.
        group_map = {}
        with groups_file.open(encoding="utf-8", newline="") as stream:
            for row in csv.DictReader(stream):
                image, group = row.get("image", "").replace("\\", "/"), row.get("group", "").strip()
                if image and group:
                    group_map[image] = group
        missing_groups = sorted(set(images) - set(group_map))
        if missing_groups:
            raise ValueError(f"groups.csv is missing group IDs for: {', '.join(missing_groups[:5])}")
        grouped = {}
        for image in images:
            grouped.setdefault(group_map[image], []).append(image)
        shuffled_groups = list(grouped.values())
        random.Random(seed).shuffle(shuffled_groups)
        split_images = {"train": [], "validation": [], "test": []}
        targets = [ratio * len(images) for ratio in ratios]
        split_names = list(split_images)
        for group_images in shuffled_groups:
            counts = [len(split_images[name]) for name in split_names]
            split_index = max(
                range(3), key=lambda index: targets[index] - counts[index]
            )
            split_images[split_names[split_index]].extend(group_images)
        for name in split_names:
            split_images[name].sort()
    else:
        random.Random(seed).shuffle(images)
        first = int(len(images) * ratios[0])
        second = first + int(len(images) * ratios[1])
        split_images = {
            "train": images[:first],
            "validation": images[first:second],
            "test": images[second:],
        }
    manifest = {
        "format": "yolo-normalized-boxes",
        "seed": seed,
        "classes": dataset["classes"],
        "splits": split_images,
    }
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    (output / "splits.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8"
    )
    return manifest


class YoloDrawingDataset:
    """Load YOLO annotations as torchvision detection samples."""

    def __init__(self, root, images, augment=False):
        """Store the dataset root, split image paths, and augmentation setting."""
        self.root = Path(root)
        self.images = [self.root / image for image in images]
        self.augment = augment
        self.classes = read_classes(root)

    def __len__(self):
        """Return the number of images in this manifest split."""
        return len(self.images)

    def __getitem__(self, index):
        """Load an image and return its tensor plus detection target dictionary."""
        import numpy as np
        import torch
        from PIL import Image, ImageEnhance

        image_path = self.images[index]
        image = Image.open(image_path).convert("RGB")
        if self.augment:
            image = ImageEnhance.Contrast(image).enhance(random.uniform(0.8, 1.2))
            image = ImageEnhance.Brightness(image).enhance(random.uniform(0.85, 1.15))
        width, height = image.size
        labels = _read_label_file(
            (self.root / "labels" / image_path.relative_to(self.root / "images")).with_suffix(".txt"),
            len(self.classes),
        )
        boxes, class_ids = [], []
        for class_id, x_center, y_center, box_width, box_height in labels:
            boxes.append([
                (x_center - box_width / 2) * width,
                (y_center - box_height / 2) * height,
                (x_center + box_width / 2) * width,
                (y_center + box_height / 2) * height,
            ])
            class_ids.append(class_id + 1)
        pixels = np.asarray(image, dtype=np.float32) / 255.0
        tensor = torch.from_numpy(pixels.transpose(2, 0, 1).copy())
        target = {
            "boxes": torch.tensor(boxes, dtype=torch.float32).reshape(-1, 4),
            "labels": torch.tensor(class_ids, dtype=torch.int64),
            "image_id": torch.tensor([index], dtype=torch.int64),
            "area": torch.tensor(
                [(box[2] - box[0]) * (box[3] - box[1]) for box in boxes],
                dtype=torch.float32,
            ),
            "iscrowd": torch.zeros((len(boxes),), dtype=torch.int64),
        }
        return tensor, target


def load_split_manifest(path):
    """Load a split manifest and check that all three splits are present."""
    manifest_path = Path(path)
    if not manifest_path.is_file():
        raise ValueError(f"Dataset split manifest not found: {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for split in ("train", "validation", "test"):
        if split not in manifest.get("splits", {}):
            raise ValueError(f"Dataset split manifest is missing '{split}'.")
    if not manifest.get("classes"):
        raise ValueError("Dataset split manifest has no classes.")
    return manifest



def dataset_quality_report(root):
    """Summarize dataset class balance and annotation coverage."""
    result = validate_dataset(root)
    counts = result["class_counts"]
    populated = [value for value in counts.values() if value > 0]

    return {
        "image_count": result["image_count"],
        "annotation_count": result["annotation_count"],
        "classes_total": len(counts),
        "classes_annotated": len(populated),
        "classes_without_annotations": [
            name for name, count in counts.items() if count == 0
        ],
        "class_counts": counts,
        "empty_annotation_images": result["empty_annotations"],
        "class_balance_ratio": (
            round(min(populated) / max(populated), 3) if populated else 0.0
        ),
    }
def validate_split_manifest(manifest, dataset_root):
    """Validate split membership, duplicates, and class consistency."""
    dataset = validate_dataset(dataset_root)
    available = set(dataset["images"])
    splits = manifest.get("splits", {})
    names = ("train", "validation", "test")

    if any(name not in splits for name in names):
        raise ValueError("Manifest must contain train, validation, and test.")

    seen = set()
    for name in names:
        for entry in splits[name]:
            if entry not in available:
                raise ValueError(f"Unknown image in {name}: {entry}")
            if entry in seen:
                raise ValueError(f"Duplicate image across splits: {entry}")
            seen.add(entry)

    if seen != available:
        raise ValueError(f"{len(available - seen)} images are missing from splits.")

    if manifest.get("classes") != dataset["classes"]:
        raise ValueError("Manifest classes do not match dataset classes.")

    return {
        "valid": True,
        "train_images": len(splits["train"]),
        "validation_images": len(splits["validation"]),
        "test_images": len(splits["test"]),
    }
def split_class_coverage(root, manifest_path):
    """Report which annotated classes appear in each dataset split."""
    root = Path(root)
    manifest = load_split_manifest(manifest_path)
    classes = read_classes(root)
    report = {}

    for split_name in ("train", "validation", "test"):
        counts = {name: 0 for name in classes}
        for image in manifest["splits"][split_name]:
            label_path = (
                root / "labels" / Path(image).relative_to("images")
            ).with_suffix(".txt")
            for label in _read_label_file(label_path, len(classes)):
                counts[classes[label[0]]] += 1

        report[split_name] = {
            "class_counts": counts,
            "missing_classes": [
                name for name, count in counts.items() if count == 0
            ],
        }

    return report


def import_annotated_images(source_root, dataset_root):
    """Import images that already have matching YOLO annotation files."""
    source_root = Path(source_root)
    dataset_root = Path(dataset_root)
    source_images = source_root / "images"
    source_labels = source_root / "labels"

    if not source_images.is_dir() or not source_labels.is_dir():
        raise ValueError("Source must contain images/ and labels/ directories.")

    imported = []
    skipped = []

    for image in sorted(source_images.rglob("*")):
        if not image.is_file() or image.suffix.lower() not in IMAGE_EXTENSIONS:
            continue

        relative = image.relative_to(source_images)
        label = (source_labels / relative).with_suffix(".txt")

        if not label.is_file():
            skipped.append(relative.as_posix())
            continue

        destination_image = dataset_root / "images" / relative
        destination_label = dataset_root / "labels" / relative.with_suffix(".txt")

        destination_image.parent.mkdir(parents=True, exist_ok=True)
        destination_label.parent.mkdir(parents=True, exist_ok=True)

        if destination_image.exists() or destination_label.exists():
            raise FileExistsError(
                f"Import would overwrite an existing file: {relative}"
            )

        shutil.copy2(image, destination_image)
        shutil.copy2(label, destination_label)
        imported.append(relative.as_posix())

    return {
        "imported_count": len(imported),
        "skipped_without_labels": skipped,
    }


def find_duplicate_images(root):
    """Find byte-identical images using SHA-256 hashes."""
    import hashlib

    root = Path(root)
    image_dir = root / "images"
    if not image_dir.is_dir():
        raise ValueError(f"Images directory not found: {image_dir}")

    hashes = {}
    for image in sorted(image_dir.rglob("*")):
        if not image.is_file() or image.suffix.lower() not in IMAGE_EXTENSIONS:
            continue

        digest = hashlib.sha256(image.read_bytes()).hexdigest()
        hashes.setdefault(digest, []).append(
            image.relative_to(root).as_posix()
        )

    return [
        {"sha256": digest, "files": files}
        for digest, files in hashes.items()
        if len(files) > 1
    ]


def create_annotation_preview(root, image_relative, output_path):
    """Render YOLO annotations over an image for manual inspection."""
    from PIL import Image, ImageDraw

    root = Path(root)
    image_path = root / image_relative
    label_path = (
        root / "labels" / Path(image_relative).relative_to("images")
    ).with_suffix(".txt")

    if not image_path.is_file():
        raise FileNotFoundError(f"Image not found: {image_path}")
    if not label_path.is_file():
        raise FileNotFoundError(f"Annotation file not found: {label_path}")

    classes = read_classes(root)
    with Image.open(image_path) as source_image:
        image = source_image.convert("RGB")

    draw = ImageDraw.Draw(image)
    width, height = image.size
    labels = _read_label_file(label_path, len(classes))

    for class_id, xc, yc, bw, bh in labels:
        x0 = (xc - bw / 2) * width
        y0 = (yc - bh / 2) * height
        x1 = (xc + bw / 2) * width
        y1 = (yc + bh / 2) * height
        draw.rectangle((x0, y0, x1, y1), outline="red", width=2)
        draw.text((x0, max(0, y0 - 14)), classes[class_id], fill="red")

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    image.save(output_path)
    image.close()
    return output_path

def main(argv=None):
    import argparse

    parser = argparse.ArgumentParser(
        description="Manage and inspect a YOLO drawing dataset."
    )
    parser.add_argument("dataset", help="Dataset root directory.")
    parser.add_argument("--init", action="store_true")
    parser.add_argument("--output", help="Create train/validation/test splits.")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--quality-report", action="store_true")
    parser.add_argument("--find-duplicates", action="store_true", help="Find byte-identical images.")
    parser.add_argument("--preview-image", help="Image path relative to dataset root, e.g. images/part1.jpg.")
    parser.add_argument("--preview-output", default="data/previews/annotation_preview.jpg")
    parser.add_argument("--import-from", help="Import an annotated YOLO dataset.")
    parser.add_argument("--validate-splits", help="Validate a splits.json manifest.")
    parser.add_argument("--class-coverage", help="Report class coverage for a manifest.")
    args = parser.parse_args(argv)

    if args.init:
        initialize_dataset(args.dataset)
        print(f"Dataset initialized: {args.dataset}")

    if args.output:
        manifest = split_dataset(args.dataset, args.output, seed=args.seed)
        print(json.dumps(
            {name: len(images) for name, images in manifest["splits"].items()},
            indent=2
        ))

    if args.import_from:
        result = import_annotated_images(args.import_from, args.dataset)
        print(json.dumps(result, indent=2))

        if result["imported_count"]:
            try:
                validation = validate_dataset(args.dataset)
                print("Dataset validation:")
                print(json.dumps({
                    "image_count": validation["image_count"],
                    "annotation_count": validation["annotation_count"],
                    "class_counts": validation["class_counts"],
                }, indent=2))
            except (ValueError, OSError) as exc:
                print(f"Imported files need attention: {exc}")

    if args.preview_image:
        output = create_annotation_preview(
            args.dataset, args.preview_image, args.preview_output
        )
        print(f"Annotation preview saved: {output}")

    if args.find_duplicates:
        duplicates = find_duplicate_images(args.dataset)
        print(json.dumps(duplicates, indent=2))

    if args.quality_report:
        print(json.dumps(dataset_quality_report(args.dataset), indent=2))

    if args.validate_splits:
        manifest = load_split_manifest(args.validate_splits)
        result = validate_split_manifest(manifest, args.dataset)
        print(json.dumps(result, indent=2))

    if args.class_coverage:
        manifest = load_split_manifest(args.class_coverage)
        validate_split_manifest(manifest, args.dataset)
        print(json.dumps(
            split_class_coverage(args.dataset, args.class_coverage),
            indent=2
        ))

    if not any((
        args.init, args.output, args.quality_report,
        args.validate_splits, args.class_coverage, args.import_from,
        args.find_duplicates, args.preview_image
    )):
        result = validate_dataset(args.dataset)
        print(
            f"Validated {result['image_count']} images "
            f"across {len(result['classes'])} classes."
        )


if __name__ == "__main__":
    main()
