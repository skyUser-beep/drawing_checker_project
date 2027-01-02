"""Prepare and load labeled engineering-drawing classification datasets."""

import argparse
import csv
import hashlib
import json
import random
from collections import Counter, defaultdict
from pathlib import Path

CLASS_NAMES = ("engineering", "not_engineering")
IMAGE_EXTENSIONS = {".bmp", ".jpeg", ".jpg", ".png", ".tif", ".tiff", ".webp"}
SPLIT_NAMES = ("train", "validation", "test")
MIN_GROUPS_PER_CLASS = len(SPLIT_NAMES)
LOW_RESOLUTION_SIDE = 128


def initialize_dataset(root):
    """Create the two class folders used to label local images."""
    root = Path(root)
    for class_name in CLASS_NAMES:
        (root / class_name).mkdir(parents=True, exist_ok=True)
    groups_path = root / "groups.csv"
    if not groups_path.exists():
        groups_path.write_text("image,group\n", encoding="utf-8")
    return root


def _read_groups(root, images):
    groups_path = root / "groups.csv"
    if not groups_path.is_file():
        raise ValueError(
            "groups.csv is required. Add a source group for every image "
            "before validating or splitting."
        )

    groups = {}
    with groups_path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not {"image", "group"}.issubset(reader.fieldnames or ()):
            raise ValueError("groups.csv must contain image and group columns.")
        for row in reader:
            image = row.get("image")
            group = row.get("group")
            if not isinstance(image, str) or not isinstance(group, str):
                continue
            image = image.replace("\\", "/").strip()
            group = group.strip()
            if not image or not group:
                continue
            if image in groups:
                raise ValueError(f"groups.csv contains duplicate image path: {image}")
            groups[image] = group

    missing = sorted(set(images) - set(groups))
    unknown = sorted(set(groups) - set(images))
    if missing:
        raise ValueError(
            "groups.csv is missing group IDs for: " + ", ".join(missing[:5])
        )
    if unknown:
        raise ValueError(
            "groups.csv contains unknown image paths: " + ", ".join(unknown[:5])
        )
    return groups


def validate_dataset(root):
    """Validate labels, image integrity, duplicates, groups, and class balance."""
    try:
        from PIL import Image
    except ImportError as exc:
        raise RuntimeError(
            "Dataset validation needs Pillow. Install the optional image-classifier dependencies."
        ) from exc

    root = Path(root)
    if not root.is_dir():
        raise ValueError(f"Dataset folder not found: {root}")

    issues = []
    image_paths = sorted(
        path
        for path in root.rglob("*")
        if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS
    )
    unlabeled = [
        path.relative_to(root).as_posix()
        for path in image_paths
        if path.relative_to(root).parts[0] not in CLASS_NAMES
    ]
    if unlabeled:
        issues.append(
            "Images outside engineering/ or not_engineering/ have no class label: "
            + ", ".join(unlabeled[:10])
        )

    images_by_class = {}
    for class_name in CLASS_NAMES:
        class_dir = root / class_name
        if not class_dir.is_dir():
            issues.append(f"Dataset class folder not found: {class_dir}")
            images_by_class[class_name] = []
            continue
        class_images = sorted(
            path.relative_to(root).as_posix()
            for path in class_dir.rglob("*")
            if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS
        )
        if not class_images:
            issues.append(f"No supported images found in {class_dir}.")
        images_by_class[class_name] = class_images

    all_class_images = [
        image
        for class_name in CLASS_NAMES
        for image in images_by_class[class_name]
    ]
    try:
        groups = _read_groups(root, all_class_images)
    except ValueError as exc:
        issues.append(str(exc))
        groups = {image: image for image in all_class_images}

    group_classes = {}
    records = []
    valid_images_by_class = {class_name: [] for class_name in CLASS_NAMES}
    duplicate_hashes = defaultdict(list)
    image_dimensions = {}
    corrupt_images = []

    for class_name in CLASS_NAMES:
        for image in images_by_class[class_name]:
            group = groups[image]
            previous_class = group_classes.setdefault(group, class_name)
            if previous_class != class_name:
                issues.append(
                    f"Drawing group '{group}' contains images with different labels."
                )

            image_path = root / image
            try:
                with Image.open(image_path) as source:
                    source.verify()
                with Image.open(image_path) as source:
                    source.load()
                    width, height = source.size
                    pixels = source.convert("RGB").tobytes()
                digest = hashlib.sha256(
                    f"{width}x{height}:".encode("ascii") + pixels
                ).hexdigest()
            except (
                EOFError,
                Image.DecompressionBombError,
                OSError,
                SyntaxError,
                ValueError,
            ) as exc:
                corrupt_images.append(image)
                issues.append(f"Corrupt or unreadable image: {image} ({exc})")
                continue

            duplicate_hashes[digest].append(image)
            image_dimensions[image] = [width, height]
            valid_images_by_class[class_name].append(image)
            records.append({
                "image": image,
                "label": class_name,
                "group": group,
            })

    duplicates = []
    duplicate_aliases = set()
    for paths in duplicate_hashes.values():
        if len(paths) < 2:
            continue
        paths = sorted(paths)
        source_groups = {groups[image] for image in paths}
        source_classes = {Path(image).parts[0] for image in paths}
        if len(source_groups) != 1 or len(source_classes) != 1:
            issues.append(
                "Duplicate image content must use one source group and one class: "
                + ", ".join(paths[:10])
            )
            continue
        canonical = paths[0]
        aliases = paths[1:]
        duplicate_aliases.update(aliases)
        duplicates.append({
            "canonical": canonical,
            "duplicates": aliases,
            "group": groups[canonical],
        })

    physical_counts = {
        class_name: len(valid_images_by_class[class_name])
        for class_name in CLASS_NAMES
    }
    if duplicate_aliases:
        records = [
            record for record in records
            if record["image"] not in duplicate_aliases
        ]
        valid_images_by_class = {
            class_name: [
                record["image"] for record in records
                if record["label"] == class_name
            ]
            for class_name in CLASS_NAMES
        }

    counts = {
        class_name: len(valid_images_by_class[class_name])
        for class_name in CLASS_NAMES
    }
    group_counts = {
        class_name: len({
            groups[image] for image in valid_images_by_class[class_name]
        })
        for class_name in CLASS_NAMES
    }
    for class_name in CLASS_NAMES:
        if group_counts[class_name] < MIN_GROUPS_PER_CLASS:
            issues.append(
                f"Class '{class_name}' has {group_counts[class_name]} independent "
                f"source groups; at least {MIN_GROUPS_PER_CLASS} are required "
                "to populate train, validation, and test."
            )

    total = sum(counts.values())
    smallest_class = min(counts.values(), default=0)
    imbalance_ratio = (
        round(max(counts.values()) / smallest_class, 3)
        if smallest_class
        else None
    )
    warnings = []
    for duplicate in duplicates:
        warnings.append(
            "Exact duplicate image content: "
            f"{duplicate['canonical']} and "
            f"{', '.join(duplicate['duplicates'])} share source group "
            f"'{duplicate['group']}' and will be counted once."
        )
    if imbalance_ratio is not None and imbalance_ratio > 2:
        warnings.append(
            f"Class count imbalance is {imbalance_ratio}:1; add examples to "
            "the smaller class where possible."
        )
    low_resolution = sorted(
        image
        for image, (width, height) in image_dimensions.items()
        if min(width, height) < LOW_RESOLUTION_SIDE
    )
    if low_resolution:
        warnings.append(
            f"{len(low_resolution)} image(s) have a side shorter than "
            f"{LOW_RESOLUTION_SIDE} pixels; review whether they contain enough detail."
        )

    if issues:
        diagnostics = [
            "Unique image counts: "
            + ", ".join(f"{name}={counts[name]}" for name in CLASS_NAMES),
            "Verified physical file counts: "
            + ", ".join(f"{name}={physical_counts[name]}" for name in CLASS_NAMES),
            "Independent source groups: "
            + ", ".join(f"{name}={group_counts[name]}" for name in CLASS_NAMES),
        ] + issues + [f"Warning: {warning}" for warning in warnings]
        raise ValueError(
            "Dataset validation failed:\n- " + "\n- ".join(diagnostics)
        )

    category_counts = {
        class_name: dict(Counter(
            Path(record["image"]).parts[1]
            if len(Path(record["image"]).parts) > 2 else "uncategorized"
            for record in records
            if record["label"] == class_name
        ))
        for class_name in CLASS_NAMES
    }
    return {
        "classes": list(CLASS_NAMES),
        "counts": counts,
        "physical_counts": physical_counts,
        "group_counts": group_counts,
        "category_counts": category_counts,
        "class_balance_ratio": imbalance_ratio,
        "image_dimensions": image_dimensions,
        "low_resolution_images": low_resolution,
        "duplicate_groups": duplicates,
        "corrupt_images": corrupt_images,
        "unlabeled_images": unlabeled,
        "warnings": warnings,
        "total_images": total,
        "images": records,
    }


def summarize_dataset(root, review_root=None):
    """Report dataset counts and gaps without changing labels or group assignments."""
    try:
        from PIL import Image
    except ImportError as exc:
        raise RuntimeError(
            "Dataset summaries need Pillow. Install the optional image-classifier dependencies."
        ) from exc

    root = Path(root)
    if not root.is_dir():
        raise ValueError(f"Dataset folder not found: {root}")
    review_root = (
        Path(review_root)
        if review_root is not None
        else root.parent / "image_classification_review"
    )
    issues = []
    missing_samples = []
    image_metadata = {}
    duplicate_hashes = defaultdict(list)

    def read_group_rows(groups_path, expected_images, required_columns):
        groups = {}
        if not groups_path.is_file():
            return groups, sorted(expected_images), []
        with groups_path.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            if not set(required_columns).issubset(reader.fieldnames or ()):
                return groups, sorted(expected_images), [
                    f"{groups_path} must contain {', '.join(required_columns)} columns."
                ]
            for row in reader:
                image = (row.get("image") or "").replace("\\", "/").strip()
                group = (row.get("group") or "").strip()
                if image and group:
                    if image in groups:
                        issues.append(f"{groups_path} has duplicate image entry: {image}")
                    groups[image] = {
                        "group": group,
                        "category": (row.get("category") or "").strip(),
                    }
        unknown = sorted(set(groups) - set(expected_images))
        if unknown:
            issues.append(
                f"{groups_path} lists unknown image paths: {', '.join(unknown[:5])}"
            )
        return (
            groups,
            sorted(set(expected_images) - set(groups)),
            [],
        )

    def inspect_images(base, paths, groups, namespace):
        unique_by_digest = {}
        for path in paths:
            relative = path.relative_to(base).as_posix()
            try:
                with Image.open(path) as source:
                    source.verify()
                with Image.open(path) as source:
                    source.load()
                    width, height = source.size
                    pixels = source.convert("RGB").tobytes()
            except (
                EOFError,
                Image.DecompressionBombError,
                OSError,
                SyntaxError,
                ValueError,
            ) as exc:
                issues.append(f"Corrupt or unreadable image: {relative} ({exc})")
                continue
            digest = hashlib.sha256(
                f"{width}x{height}:".encode("ascii") + pixels
            ).hexdigest()
            group_key = (
                f"{namespace}/{relative}"
                if namespace in CLASS_NAMES else relative
            )
            group_info = groups.get(group_key, {})
            image_metadata[f"{namespace}/{relative}"] = {
                "width": width,
                "height": height,
                "source_group": group_info.get("group"),
            }
            duplicate_hashes[digest].append({
                "path": f"{namespace}/{relative}",
                "group": group_info.get("group"),
                "class": namespace,
            })
            unique_by_digest.setdefault(digest, {
                "path": relative,
                "group": group_info.get("group"),
            })
        return unique_by_digest

    class_summaries = {}
    all_dataset_images = {}
    for class_name in CLASS_NAMES:
        class_dir = root / class_name
        paths = sorted(
            path
            for path in class_dir.rglob("*")
            if class_dir.is_dir()
            and path.is_file()
            and path.suffix.lower() in IMAGE_EXTENSIONS
        )
        relative_paths = {
            path.relative_to(root).as_posix()
            for path in paths
        }
        all_dataset_images.update({path: class_name for path in relative_paths})
    groups, missing_group_rows, group_issues = read_group_rows(
        root / "groups.csv", all_dataset_images, ("image", "group")
    )
    issues.extend(group_issues)
    unlabeled_images = sorted(
        path.relative_to(root).as_posix()
        for path in root.rglob("*")
        if path.is_file()
        and path.suffix.lower() in IMAGE_EXTENSIONS
        and path.relative_to(root).parts[0] not in CLASS_NAMES
    )
    if unlabeled_images:
        issues.append(
            "Images outside engineering/ or not_engineering/ have no class label: "
            + ", ".join(unlabeled_images[:5])
        )
    group_classes = {}
    for image, class_name in all_dataset_images.items():
        group = groups.get(image, {}).get("group")
        if group:
            previous_class = group_classes.setdefault(group, class_name)
            if previous_class != class_name:
                issues.append(
                    f"Source group '{group}' contains images with different classes."
                )
    for image in missing_group_rows:
        issues.append(f"groups.csv has no source group for {image}.")

    for class_name in CLASS_NAMES:
        class_dir = root / class_name
        paths = sorted(
            path
            for path in class_dir.rglob("*")
            if class_dir.is_dir()
            and path.is_file()
            and path.suffix.lower() in IMAGE_EXTENSIONS
        )
        unique = inspect_images(class_dir, paths, groups, class_name) if class_dir.is_dir() else {}
        source_groups = {
            record["group"]
            for record in unique.values()
            if record["group"]
        }
        missing_groups = max(0, MIN_GROUPS_PER_CLASS - len(source_groups))
        class_summaries[class_name] = {
            "file_count": len(paths),
            "unique_images": len(unique),
            "source_groups": len(source_groups),
            "missing_group_rows": sum(
                1 for path in paths
                if path.relative_to(root).as_posix() in missing_group_rows
            ),
            "additional_independent_groups_to_split": missing_groups,
        }
        if missing_groups:
            missing_samples.append(
                f"{class_name}: add {missing_groups} independent source group(s) "
                "to populate train, validation, and test."
            )

    review_categories = {}
    if review_root.is_dir():
        review_paths = sorted(
            path
            for path in review_root.rglob("*")
            if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS
        )
        review_relatives = {
            path.relative_to(review_root).as_posix()
            for path in review_paths
        }
        review_groups, missing_review_rows, review_issues = read_group_rows(
            review_root / "groups.csv",
            review_relatives,
            ("image", "group"),
        )
        issues.extend(review_issues)
        if missing_review_rows:
            issues.append(
                "Review-only images missing group rows: "
                + ", ".join(missing_review_rows[:5])
            )
        paths_by_category = defaultdict(list)
        for path in review_paths:
            relative = path.relative_to(review_root).as_posix()
            info = review_groups.get(relative, {})
            category = info.get("category") or Path(relative).parts[0]
            if category.startswith("positive_"):
                category = category[len("positive_"):]
            paths_by_category[category].append(path)
        for category, paths in sorted(paths_by_category.items()):
            unique = inspect_images(
                review_root, paths, review_groups, f"review:{category}"
            )
            review_categories[category] = {
                "file_count": len(paths),
                "unique_images": len(unique),
                "source_groups": len({
                    record["group"]
                    for record in unique.values()
                    if record["group"]
                }),
                "included_in_binary_training": False,
            }

    duplicates = []
    for records in duplicate_hashes.values():
        if len(records) > 1:
            records = sorted(records, key=lambda record: record["path"])
            duplicates.append({
                "canonical": records[0]["path"],
                "duplicates": [record["path"] for record in records[1:]],
                "groups": sorted({
                    record["group"] for record in records if record["group"]
                }),
                "classes": sorted({record["class"] for record in records}),
            })
            groups_for_duplicate = {
                record["group"] for record in records if record["group"]
            }
            classes_for_duplicate = {record["class"] for record in records}
            if len(groups_for_duplicate) > 1 or len(classes_for_duplicate) > 1:
                issues.append(
                    "Exact duplicate content has different source groups or classes: "
                    + ", ".join(record["path"] for record in records[:5])
                )

    if review_categories:
        missing_samples.append(
            "CAD inspection review examples are reported separately and are not "
            "binary training labels."
        )
    return {
        "dataset": str(root),
        "classes": class_summaries,
        "review_categories": review_categories,
        "duplicates": duplicates,
        "image_metadata": image_metadata,
        "missing_samples": missing_samples,
        "issues": issues,
    }


def split_dataset(root, output, ratios=(0.7, 0.15, 0.15), seed=42):
    """Write stratified split lists while keeping each drawing group intact."""
    if len(ratios) != 3 or any(ratio <= 0 for ratio in ratios):
        raise ValueError("Provide positive train, validation, and test ratios.")
    if abs(sum(ratios) - 1.0) > 1e-6:
        raise ValueError("Train, validation, and test ratios must sum to 1.")

    dataset = validate_dataset(root)
    grouped = {class_name: {} for class_name in CLASS_NAMES}
    for record in dataset["images"]:
        grouped[record["label"]].setdefault(record["group"], []).append(record["image"])

    split_images = {name: [] for name in SPLIT_NAMES}
    rng = random.Random(seed)
    for class_name in CLASS_NAMES:
        groups = list(grouped[class_name].values())
        if len(groups) < len(SPLIT_NAMES):
            raise ValueError(
                f"Class '{class_name}' needs at least three independent image "
                "groups to populate train, validation, and test."
            )
        rng.shuffle(groups)
        target_counts = {
            name: ratio * sum(len(group) for group in groups)
            for name, ratio in zip(SPLIT_NAMES, ratios)
        }
        counts = {name: 0 for name in SPLIT_NAMES}

        # Seed each partition with an independent group so every split contains
        # examples of both classes before balancing the remaining groups.
        for name, group in zip(SPLIT_NAMES, groups[:len(SPLIT_NAMES)]):
            split_images[name].extend(group)
            counts[name] += len(group)

        for group in groups[len(SPLIT_NAMES):]:
            selected = max(
                SPLIT_NAMES,
                key=lambda name: target_counts[name] - counts[name],
            )
            split_images[selected].extend(group)
            counts[selected] += len(group)

    for name in SPLIT_NAMES:
        split_images[name].sort()

    manifest = {
        "format": "engineering-drawing-image-classes",
        "format_version": 2,
        "seed": seed,
        "ratios": list(ratios),
        "classes": list(CLASS_NAMES),
        "splits": split_images,
        "groups": {
            record["image"]: record["group"]
            for record in dataset["images"]
        },
    }
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    manifest_path = output / "splits.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def load_split_manifest(path, root):
    """Load a manifest and reject missing, duplicated, or leaking image paths."""
    path = Path(path)
    if not path.is_file():
        raise ValueError(f"Classification split manifest not found: {path}")
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict):
        raise ValueError("Classification split manifest must contain an object.")
    if manifest.get("classes") != list(CLASS_NAMES):
        raise ValueError("Classification manifest has an unsupported class order.")
    if manifest.get("format_version") != 2:
        raise ValueError(
            "Classification manifest lacks source-group metadata; regenerate the splits."
        )
    groups = manifest.get("groups")
    if not isinstance(groups, dict):
        raise ValueError("Classification manifest has no source-group assignments.")
    split_images = manifest.get("splits")
    if not isinstance(split_images, dict):
        raise ValueError("Classification manifest has no split lists.")

    seen = set()
    seen_groups = {}
    group_classes = {}
    root = Path(root)
    for split_name in SPLIT_NAMES:
        images = split_images.get(split_name)
        if not isinstance(images, list) or not images:
            raise ValueError(f"Classification split '{split_name}' is empty or missing.")
        for image in images:
            if not isinstance(image, str) or not image:
                raise ValueError(f"Image path in split '{split_name}' is invalid.")
            if image in seen:
                raise ValueError(f"Image appears in more than one split: {image}")
            seen.add(image)
            relative_path = Path(image)
            if relative_path.is_absolute() or ".." in relative_path.parts:
                raise ValueError(f"Image path must stay inside the dataset: {image}")
            parts = relative_path.parts
            if not parts or parts[0] not in CLASS_NAMES:
                raise ValueError(f"Image path has no recognized class folder: {image}")
            if not (root / relative_path).is_file():
                raise ValueError(f"Image listed in split manifest is missing: {image}")
            group = groups.get(image)
            if not isinstance(group, str) or not group.strip():
                raise ValueError(f"Image has no source group in manifest: {image}")
            previous_split = seen_groups.setdefault(group, split_name)
            if previous_split != split_name:
                raise ValueError(
                    f"Source group '{group}' appears in more than one split."
                )
            previous_class = group_classes.setdefault(group, parts[0])
            if previous_class != parts[0]:
                raise ValueError(
                    f"Source group '{group}' contains images with different labels."
                )

    if set(groups) != seen:
        raise ValueError("Manifest source groups do not match its split image list.")
    current_dataset = validate_dataset(root)
    current_groups = {
        record["image"]: record["group"]
        for record in current_dataset["images"]
    }
    if set(current_groups) != seen:
        raise ValueError(
            "Dataset images changed since splitting; regenerate the split manifest."
        )
    if current_groups != groups:
        raise ValueError(
            "groups.csv changed since splitting; regenerate the split manifest."
        )
    return manifest


def image_to_tensor(image, image_size=128):
    """Resize and convert a Pillow image to the model's normalized RGB tensor."""
    try:
        import numpy as np
        import torch
        from PIL import Image, ImageOps
    except ImportError as exc:
        raise RuntimeError(
            "Image classification needs PyTorch, NumPy, and Pillow."
        ) from exc

    padded = ImageOps.pad(
        image.convert("RGB"),
        (image_size, image_size),
        method=Image.Resampling.LANCZOS,
        color=(255, 255, 255),
    )
    pixels = np.asarray(padded, dtype=np.float32) / 255.0
    return torch.from_numpy(pixels.transpose(2, 0, 1).copy())


class ImageClassificationDataset:
    """Load class-folder images as samples for a classifier."""

    def __init__(self, root, images, augment=False, image_size=128):
        self.root = Path(root)
        self.images = list(images)
        self.augment = augment
        self.image_size = image_size

    def __len__(self):
        return len(self.images)

    def __getitem__(self, index):
        from PIL import Image, ImageEnhance

        image_path = self.root / self.images[index]
        class_name = Path(self.images[index]).parts[0]
        label = CLASS_NAMES.index(class_name)
        image = Image.open(image_path).convert("RGB")
        if self.augment:
            image = ImageEnhance.Contrast(image).enhance(random.uniform(0.9, 1.1))
            image = ImageEnhance.Brightness(image).enhance(random.uniform(0.9, 1.1))
            image = image.rotate(random.uniform(-2.0, 2.0), fillcolor="white")
        return image_to_tensor(image, self.image_size), label


def main(argv=None):
    """Initialize, validate, summarize, and split a local classification dataset."""
    parser = argparse.ArgumentParser(
        description="Prepare a local engineering-drawing image dataset."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    initialize = subparsers.add_parser("init")
    initialize.add_argument("dataset")
    validate = subparsers.add_parser("validate")
    validate.add_argument("dataset")
    summarize = subparsers.add_parser("summary")
    summarize.add_argument("dataset")
    summarize.add_argument("--review-root")
    split = subparsers.add_parser("split")
    split.add_argument("dataset")
    split.add_argument("--output", required=True)
    split.add_argument("--seed", type=int, default=42)
    args = parser.parse_args(argv)

    if args.command == "init":
        initialize_dataset(args.dataset)
        print(f"Dataset class folders initialized at {args.dataset}")
    elif args.command == "validate":
        try:
            dataset = validate_dataset(args.dataset)
        except ValueError as exc:
            parser.error(str(exc))
        summary = {
            key: value
            for key, value in dataset.items()
            if key != "images"
        }
        print(json.dumps(summary, indent=2))
    elif args.command == "summary":
        try:
            summary = summarize_dataset(args.dataset, args.review_root)
        except (RuntimeError, ValueError) as exc:
            parser.error(str(exc))
        print(json.dumps(summary, indent=2))
    else:
        try:
            manifest = split_dataset(args.dataset, args.output, seed=args.seed)
        except ValueError as exc:
            parser.error(str(exc))
        print(json.dumps(
            {name: len(images) for name, images in manifest["splits"].items()},
            indent=2,
        ))


if __name__ == "__main__":
    main()
