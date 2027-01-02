"""Measure detector performance on a labeled data split."""

import argparse
import json
from pathlib import Path

from .dataset import YoloDrawingDataset, load_split_manifest
from .detection_model import create_detector


def _iou(first, second):
    """Compute intersection-over-union for two ``[x0, y0, x1, y1]`` boxes."""
    x0 = max(first[0], second[0])
    y0 = max(first[1], second[1])
    x1 = min(first[2], second[2])
    y1 = min(first[3], second[3])
    intersection = max(0, x1 - x0) * max(0, y1 - y0)
    area_a = max(0, first[2] - first[0]) * max(0, first[3] - first[1])
    area_b = max(0, second[2] - second[0]) * max(0, second[3] - second[1])
    union = area_a + area_b - intersection
    return intersection / union if union else 0.0


def _average_precision(true_positives, false_positives, total_ground_truths):
    """Calculate 101-point interpolated average precision for one class."""
    if not total_ground_truths:
        return None
    cumulative_tp, cumulative_fp = 0, 0
    recalls, precisions = [], []
    for true_positive, false_positive in zip(true_positives, false_positives):
        cumulative_tp += true_positive
        cumulative_fp += false_positive
        recalls.append(cumulative_tp / total_ground_truths)
        precisions.append(cumulative_tp / max(1, cumulative_tp + cumulative_fp))
    values = []
    for threshold in (step / 100 for step in range(101)):
        values.append(max(
            (precision for recall, precision in zip(recalls, precisions)
             if recall >= threshold),
            default=0.0,
        ))
    return sum(values) / len(values)


def evaluate_detector(model, dataset, classes, device="cpu", score_threshold=0.25):
    """Compare detector outputs with labeled boxes at IoU 0.5."""
    import torch

    model.eval()
    targets, predictions = [], []
    with torch.inference_mode():
        for image, target in dataset:
            output = model([image.to(device)])[0]
            targets.append({
                "boxes": target["boxes"].tolist(),
                "labels": target["labels"].tolist(),
            })
            predictions.append([
                (float(score), int(label), box)
                for score, label, box in zip(
                    output["scores"].cpu().tolist(),
                    output["labels"].cpu().tolist(),
                    output["boxes"].cpu().tolist(),
                )
                if score >= score_threshold
            ])

    class_count = len(classes)
    confusion = [[0 for _ in range(class_count + 1)] for _ in range(class_count + 1)]
    all_tp, all_fp, total_gt = 0, 0, 0
    ap_by_class = {}

    # Match detections to same-class ground truth by IoU to build AP and
    # precision/recall values for each annotated class.
    for class_id, class_name in enumerate(classes, 1):
        candidates = []
        class_gt_count = 0
        for image_index, target in enumerate(targets):
            boxes = [
                box for box, label in zip(target["boxes"], target["labels"])
                if label == class_id
            ]
            class_gt_count += len(boxes)
            for score, label, box in predictions[image_index]:
                if label == class_id:
                    candidates.append((score, image_index, box))
        matched = [set() for _ in targets]
        true_positives, false_positives = [], []
        for _, image_index, box in sorted(candidates, reverse=True):
            boxes = [
                (index, target_box)
                for index, (target_box, label) in enumerate(zip(
                    targets[image_index]["boxes"], targets[image_index]["labels"]
                ))
                if label == class_id and index not in matched[image_index]
            ]
            best = max(boxes, key=lambda pair: _iou(box, pair[1]), default=None)
            if best and _iou(box, best[1]) >= 0.5:
                matched[image_index].add(best[0])
                true_positives.append(1)
                false_positives.append(0)
            else:
                true_positives.append(0)
                false_positives.append(1)
        ap_by_class[class_name] = _average_precision(
            true_positives, false_positives, class_gt_count
        )
        all_tp += sum(true_positives)
        all_fp += sum(false_positives)
        total_gt += class_gt_count

    for image_index, target in enumerate(targets):
        matched_gt, matched_predictions = set(), set()
        scored = sorted(
            enumerate(predictions[image_index]),
            key=lambda item: item[1][0],
            reverse=True,
        )
        for prediction_index, (_, label, box) in scored:
            best = max(
                (
                    (gt_index, gt_box, gt_label)
                    for gt_index, (gt_box, gt_label) in enumerate(zip(
                        target["boxes"], target["labels"]
                    ))
                    if gt_index not in matched_gt
                ),
                key=lambda item: _iou(box, item[1]),
                default=None,
            )
            if best and _iou(box, best[1]) >= 0.5:
                matched_gt.add(best[0])
                matched_predictions.add(prediction_index)
                confusion[best[2] - 1][label - 1] += 1
            else:
                confusion[class_count][label - 1] += 1
        for gt_index, label in enumerate(target["labels"]):
            if gt_index not in matched_gt:
                confusion[label - 1][class_count] += 1

    precision = all_tp / max(1, all_tp + all_fp)
    recall = all_tp / max(1, total_gt)
    valid_aps = [value for value in ap_by_class.values() if value is not None]
    return {
        "precision": precision,
        "recall": recall,
        "f1": 2 * precision * recall / max(1e-12, precision + recall),
        "map50": sum(valid_aps) / len(valid_aps) if valid_aps else None,
        "ap50_per_class": ap_by_class,
        "confusion_matrix": confusion,
        "confusion_matrix_labels": classes + ["background"],
        "iou_threshold": 0.5,
        "score_threshold": score_threshold,
        "evaluated_images": len(dataset),
    }


def main(argv=None):
    """Load a checkpoint, evaluate a selected split, and save metrics as JSON."""
    parser = argparse.ArgumentParser(description="Evaluate a local drawing symbol detector.")
    parser.add_argument("--dataset", required=True, help="Source dataset containing images/, labels/, classes.txt.")
    parser.add_argument("--splits", required=True, help="Path to splits.json created by dataset.py.")
    parser.add_argument("--checkpoint", required=True)
    parser.add_argument("--split", choices=("validation", "test"), default="test")
    parser.add_argument("--output", default="evaluation.json")
    args = parser.parse_args(argv)

    import torch
    manifest = load_split_manifest(args.splits)
    if not manifest["splits"][args.split]:
        raise SystemExit(f"The {args.split} split is empty; prepare more labeled drawings.")
    checkpoint = torch.load(args.checkpoint, map_location="cpu", weights_only=True)
    classes = manifest["classes"]
    if checkpoint.get("classes") != classes:
        raise SystemExit("Checkpoint class list does not match the dataset.")
    model = create_detector(len(classes))
    model.load_state_dict(checkpoint["state_dict"])
    model.to("cpu")
    dataset = YoloDrawingDataset(args.dataset, manifest["splits"][args.split])
    metrics = evaluate_detector(model, dataset, classes)
    output = Path(args.output)
    output.write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    print(json.dumps(metrics, indent=2))


if __name__ == "__main__":
    main()
