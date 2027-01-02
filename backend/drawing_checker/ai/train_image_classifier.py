"""Train and evaluate the local engineering-drawing image classifier."""

import argparse
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
import random

from .image_classification_dataset import (
    CLASS_NAMES,
    ImageClassificationDataset,
    SPLIT_NAMES,
    load_split_manifest,
)
from .image_classifier import (
    DEFAULT_MODEL_DIR,
    ENGINEERING_THRESHOLD,
    IMAGE_SIZE,
    NON_ENGINEERING_THRESHOLD,
    create_image_classifier,
)


def _import_torch():
    try:
        import torch
        from torch.utils.data import DataLoader
    except ImportError as exc:
        raise RuntimeError(
            "Classifier training requires the optional CPU PyTorch packages. "
            "Install requirements-ai-training.txt using the CPU wheel index."
        ) from exc
    return torch, DataLoader


def _class_metrics(true_labels, predicted_labels, class_id):
    true_positive = sum(
        true == class_id and predicted == class_id
        for true, predicted in zip(true_labels, predicted_labels)
    )
    false_positive = sum(
        true != class_id and predicted == class_id
        for true, predicted in zip(true_labels, predicted_labels)
    )
    false_negative = sum(
        true == class_id and predicted != class_id
        for true, predicted in zip(true_labels, predicted_labels)
    )
    precision = true_positive / (true_positive + false_positive) if (
        true_positive + false_positive
    ) else 0.0
    recall = true_positive / (true_positive + false_negative) if (
        true_positive + false_negative
    ) else 0.0
    f1 = 2 * precision * recall / (precision + recall) if (
        precision + recall
    ) else 0.0
    return {
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "support": sum(true == class_id for true in true_labels),
    }


def evaluate_classifier(model, loader, device="cpu"):
    """Measure classification and conservative screening results on one split."""
    torch, _ = _import_torch()
    model.eval()
    true_labels, predicted_labels, engineering_scores = [], [], []
    loss_total = 0.0
    sample_count = 0
    criterion = torch.nn.CrossEntropyLoss()
    with torch.inference_mode():
        for images, labels in loader:
            images = images.to(device)
            labels = labels.to(device)
            logits = model(images)
            loss_total += float(criterion(logits, labels)) * len(labels)
            probabilities = torch.softmax(logits, dim=1)
            predictions = probabilities.argmax(dim=1)
            true_labels.extend(labels.cpu().tolist())
            predicted_labels.extend(predictions.cpu().tolist())
            engineering_scores.extend(probabilities[:, 0].cpu().tolist())
            sample_count += len(labels)

    confusion = [[0, 0], [0, 0]]
    screening_confusion = [[0, 0, 0], [0, 0, 0]]
    screening_decisions = ("engineering", "not_engineering", "uncertain")
    for true, predicted, score in zip(
        true_labels, predicted_labels, engineering_scores
    ):
        confusion[true][predicted] += 1
        if score >= ENGINEERING_THRESHOLD:
            decision = 0
        elif score <= NON_ENGINEERING_THRESHOLD:
            decision = 1
        else:
            decision = 2
        screening_confusion[true][decision] += 1

    confident_count = sum(
        row[0] + row[1] for row in screening_confusion
    )
    non_engineering_false_accepts = screening_confusion[1][0]
    return {
        "sample_count": sample_count,
        "loss": loss_total / max(1, sample_count),
        "accuracy": sum(confusion[index][index] for index in range(2))
        / max(1, sample_count),
        "class_metrics": {
            class_name: _class_metrics(true_labels, predicted_labels, class_id)
            for class_id, class_name in enumerate(CLASS_NAMES)
        },
        "confusion_matrix": {
            "labels": list(CLASS_NAMES),
            "counts": confusion,
        },
        "screening": {
            "decision_labels": list(screening_decisions),
            "confusion_matrix": screening_confusion,
            "coverage": confident_count / max(1, sample_count),
            "uncertain_count": sample_count - confident_count,
            "non_engineering_false_accepts": non_engineering_false_accepts,
            "engineering_threshold": ENGINEERING_THRESHOLD,
            "not_engineering_threshold": NON_ENGINEERING_THRESHOLD,
        },
    }


def _make_loader(torch, DataLoader, root, images, augment, batch_size):
    dataset = ImageClassificationDataset(
        root,
        images,
        augment=augment,
        image_size=IMAGE_SIZE,
    )
    return DataLoader(
        dataset,
        batch_size=batch_size,
        shuffle=augment,
        num_workers=0,
    )


def _mean_loss(model, loader, criterion, device):
    torch, _ = _import_torch()
    model.eval()
    total_loss, total_samples = 0.0, 0
    with torch.inference_mode():
        for images, labels in loader:
            images, labels = images.to(device), labels.to(device)
            loss = criterion(model(images), labels)
            total_loss += float(loss) * len(labels)
            total_samples += len(labels)
    return total_loss / max(1, total_samples)


def train(args):
    """Train on the train split, select by validation loss, and report test metrics."""
    torch, DataLoader = _import_torch()
    random.seed(args.seed)
    torch.manual_seed(args.seed)
    root = Path(args.dataset)
    manifest = load_split_manifest(args.splits, root)
    for split_name in SPLIT_NAMES:
        present = {
            Path(image).parts[0]
            for image in manifest["splits"][split_name]
        }
        if present != set(CLASS_NAMES):
            raise ValueError(
                f"The {split_name} split must contain examples from both classes."
            )

    loaders = {
        "train": _make_loader(
            torch, DataLoader, root, manifest["splits"]["train"], True, args.batch_size
        ),
        "validation": _make_loader(
            torch, DataLoader, root, manifest["splits"]["validation"], False, args.batch_size
        ),
        "test": _make_loader(
            torch, DataLoader, root, manifest["splits"]["test"], False, args.batch_size
        ),
    }
    model = create_image_classifier()
    device = torch.device("cpu")
    model.to(device)
    train_counts = [
        sum(
            Path(image).parts[0] == class_name
            for image in manifest["splits"]["train"]
        )
        for class_name in CLASS_NAMES
    ]
    if not all(train_counts):
        raise ValueError("The training split must contain both image classes.")
    total = sum(train_counts)
    class_weights = torch.tensor(
        [total / (len(CLASS_NAMES) * count) for count in train_counts],
        dtype=torch.float32,
    )
    criterion = torch.nn.CrossEntropyLoss(weight=class_weights)
    optimizer = torch.optim.AdamW(
        model.parameters(),
        lr=args.learning_rate,
        weight_decay=0.0001,
    )

    best_loss = float("inf")
    best_state = None
    for epoch in range(args.epochs):
        model.train()
        running_loss, seen = 0.0, 0
        for images, labels in loaders["train"]:
            images, labels = images.to(device), labels.to(device)
            optimizer.zero_grad()
            loss = criterion(model(images), labels)
            loss.backward()
            optimizer.step()
            running_loss += float(loss.detach()) * len(labels)
            seen += len(labels)

        validation_loss = _mean_loss(
            model, loaders["validation"], criterion, device
        )
        training_loss = running_loss / max(1, seen)
        print(
            f"epoch {epoch + 1}/{args.epochs}: "
            f"training_loss={training_loss:.6f} "
            f"validation_loss={validation_loss:.6f}"
        )
        if validation_loss < best_loss:
            best_loss = validation_loss
            best_state = deepcopy(model.state_dict())

    if best_state is None:
        raise RuntimeError("Training did not produce a validation checkpoint.")
    model.load_state_dict(best_state)
    validation_metrics = evaluate_classifier(
        model, loaders["validation"], device
    )
    test_metrics = evaluate_classifier(model, loaders["test"], device)

    version = datetime.now(timezone.utc).strftime("v%Y%m%d_%H%M%S")
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    checkpoint_path = output_dir / f"engineering_drawing_{version}.pt"
    checkpoint = {
        "architecture": "drawing_image_cnn_v1",
        "version": version,
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "classes": list(CLASS_NAMES),
        "image_size": IMAGE_SIZE,
        "engineering_threshold": ENGINEERING_THRESHOLD,
        "not_engineering_threshold": NON_ENGINEERING_THRESHOLD,
        "validation_loss": best_loss,
        "validation_metrics": validation_metrics,
        "state_dict": model.state_dict(),
    }
    torch.save(checkpoint, checkpoint_path)
    validation_path = output_dir / f"engineering_drawing_{version}.validation.json"
    test_path = output_dir / f"engineering_drawing_{version}.test.json"
    validation_path.write_text(
        json.dumps(validation_metrics, indent=2), encoding="utf-8"
    )
    test_path.write_text(json.dumps(test_metrics, indent=2), encoding="utf-8")
    latest_path = output_dir / "latest.json"
    latest_path.write_text(
        json.dumps({
            "version": version,
            "checkpoint": checkpoint_path.name,
        }, indent=2),
        encoding="utf-8",
    )
    print(f"checkpoint: {checkpoint_path}")
    print(f"validation metrics: {validation_path}")
    print(f"held-out test metrics: {test_path}")
    print(json.dumps(test_metrics, indent=2))
    return checkpoint_path, validation_metrics, test_metrics


def main(argv=None):
    """Parse CPU training options and start classifier training."""
    parser = argparse.ArgumentParser(
        description="Train a local engineering-drawing image classifier on CPU."
    )
    parser.add_argument("--dataset", required=True, help="Labeled class-folder dataset.")
    parser.add_argument("--splits", required=True, help="Path to splits.json.")
    parser.add_argument("--output-dir", default=str(DEFAULT_MODEL_DIR))
    parser.add_argument("--epochs", type=int, default=20)
    parser.add_argument("--batch-size", type=int, default=8)
    parser.add_argument("--learning-rate", type=float, default=0.001)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args(argv)
    if args.epochs < 1 or args.batch_size < 1 or args.learning_rate <= 0:
        parser.error("epochs, batch size, and learning rate must be positive.")
    train(args)


if __name__ == "__main__":
    main()
