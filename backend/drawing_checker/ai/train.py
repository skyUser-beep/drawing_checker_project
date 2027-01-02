"""Train and version a local detector using annotated drawing images."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path

from .dataset import YoloDrawingDataset, load_split_manifest
from .detection_model import create_detector
from .evaluate import evaluate_detector


def train(args):
    """Train the detector and save its checkpoint and validation metrics."""
    try:
        import torch
        from torch.utils.data import DataLoader
    except ImportError as exc:
        raise RuntimeError(
            "Training requires the optional PyTorch CPU packages. "
            "See README.md for the local install command."
        ) from exc

    manifest = load_split_manifest(args.splits)
    if not manifest["splits"]["train"]:
        raise ValueError("The training split is empty; prepare more annotated images.")
    if not manifest["splits"]["validation"]:
        raise ValueError("The validation split is empty; prepare more annotated images.")
    classes = manifest["classes"]
    train_data = YoloDrawingDataset(
        args.dataset, manifest["splits"]["train"], augment=True
    )
    validation_data = YoloDrawingDataset(
        args.dataset, manifest["splits"]["validation"]
    )
    loader = DataLoader(
        train_data,
        batch_size=args.batch_size,
        shuffle=True,
        num_workers=0,
        collate_fn=lambda batch: tuple(zip(*batch)),
    )
    # Start from random weights so the project does not assume a generic
    # pretrained model is valid for engineering drawing symbols.
    model = create_detector(len(classes))
    device = torch.device("cpu")
    model.to(device)
    optimizer = torch.optim.SGD(
        [parameter for parameter in model.parameters() if parameter.requires_grad],
        lr=args.learning_rate,
        momentum=0.9,
        weight_decay=0.0005,
    )

    for epoch in range(args.epochs):
        model.train()
        running_loss = 0.0
        for images, targets in loader:
            images = [image.to(device) for image in images]
            targets = [{key: value.to(device) for key, value in target.items()}
                       for target in targets]
            losses = model(images, targets)
            loss = sum(loss_value for loss_value in losses.values())
            optimizer.zero_grad()
            loss.backward()
            optimizer.step()
            running_loss += float(loss.detach())
        mean_loss = running_loss / max(1, len(loader))
        print(f"epoch {epoch + 1}/{args.epochs}: training_loss={mean_loss:.6f}")

    # Report actual validation results; no expected or synthetic scores are used.
    metrics = evaluate_detector(model, validation_data, classes)
    version = datetime.now(timezone.utc).strftime("v%Y%m%d_%H%M%S")
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    checkpoint_path = output_dir / f"drawing_symbols_{version}.pt"
    # Versioned filenames preserve earlier runs; latest.json is only a pointer.
    checkpoint = {
        "architecture": "fasterrcnn_mobilenet_v3_large_fpn",
        "version": version,
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "classes": classes,
        "state_dict": model.state_dict(),
    }
    torch.save(checkpoint, checkpoint_path)
    metrics_path = checkpoint_path.with_suffix(".metrics.json")
    metrics_path.write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    latest = output_dir / "latest.json"
    latest.write_text(
        json.dumps({"version": version, "checkpoint": checkpoint_path.name}, indent=2),
        encoding="utf-8",
    )
    print(f"checkpoint: {checkpoint_path}")
    print(f"validation metrics: {metrics_path}")
    print(json.dumps(metrics, indent=2))
    return checkpoint_path, metrics


def main(argv=None):
    """Parse CPU training options and start the training workflow."""
    parser = argparse.ArgumentParser(description="Train a local drawing symbol detector on CPU.")
    parser.add_argument("--dataset", required=True, help="YOLO-format dataset root.")
    parser.add_argument("--splits", required=True, help="Path to splits.json.")
    parser.add_argument("--output-dir", default="models/symbol_detector")
    parser.add_argument("--epochs", type=int, default=10)
    parser.add_argument("--batch-size", type=int, default=1)
    parser.add_argument("--learning-rate", type=float, default=0.005)
    args = parser.parse_args(argv)
    if args.epochs < 1 or args.batch_size < 1 or args.learning_rate <= 0:
        parser.error("epochs, batch-size, and learning-rate must be positive.")
    train(args)


if __name__ == "__main__":
    main()
