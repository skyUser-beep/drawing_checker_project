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
    """Check that supported images have valid matching label files."""
    root = Path(root)
    classes = read_classes(root)
    image_dir, label_dir = root / "images", root / "labels"
    if not image_dir.is_dir() or not label_dir.is_dir():
        raise ValueError("Dataset must contain images/ and labels/ directories.")
    images = sorted(
        path for path in image_dir.rglob("*")
        if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS
    )
    if not images:
        raise ValueError(f"No JPG/JPEG/PNG images found in {image_dir}.")

    records = []
    for image_path in images:
        label_path = label_dir / image_path.relative_to(image_dir).with_suffix(".txt")
        if not label_path.is_file():
            raise ValueError(f"Missing annotation file for {image_path}: {label_path}")
        _read_label_file(label_path, len(classes))
        records.append(image_path.relative_to(root).as_posix())
    return {"classes": classes, "images": records}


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


def main(argv=None):
    """Expose dataset initialization, validation, and splitting as a CLI."""
    import argparse

    parser = argparse.ArgumentParser(
        description="Initialize, validate, and split a local YOLO-format drawing dataset."
    )
    parser.add_argument("dataset", help="Dataset root with images/, labels/, and classes.txt.")
    parser.add_argument("--init", action="store_true", help="Create empty dataset folders and classes.txt.")
    parser.add_argument("--output", help="Write the reproducible train/validation/test split manifest.")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args(argv)
    if args.init:
        initialize_dataset(args.dataset)
        print(f"Dataset folders initialized at {args.dataset}")
    if args.output:
        manifest = split_dataset(args.dataset, args.output, seed=args.seed)
        print(json.dumps({name: len(images) for name, images in manifest["splits"].items()}, indent=2))
    if not args.init and not args.output:
        result = validate_dataset(args.dataset)
        print(f"Validated {len(result['images'])} images across {len(result['classes'])} classes.")


if __name__ == "__main__":
    main()
