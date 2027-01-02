"""Run local CPU inference with a trained symbol detector."""

import os

from .detection_model import create_detector  # Rebuild the same model used for training.


def detect_symbols(image, checkpoint_path, score_threshold=0.5):
    """Detect trained symbol classes and return their boxes and confidence."""
    try:
        import torch
        import numpy as np
    except ImportError as exc:
        raise RuntimeError(
            "Symbol inference needs the optional PyTorch CPU packages. "
            "See README.md for the local install command."
        ) from exc
    if not os.path.isfile(checkpoint_path):
        raise FileNotFoundError(f"Symbol detector checkpoint not found: {checkpoint_path}")

    checkpoint = torch.load(checkpoint_path, map_location="cpu", weights_only=True)
    classes = checkpoint.get("classes")
    state_dict = checkpoint.get("state_dict")
    if not classes or not state_dict:
        raise ValueError("The symbol detector checkpoint is missing classes or model weights.")
    model = create_detector(len(classes))
    model.load_state_dict(state_dict)
    model.to("cpu")
    model.eval()

    # Keep inference bounded on CPU, then undo this scale for preview alignment.
    source = image.convert("RGB")
    original_width, original_height = source.size
    max_side = 1600
    scale = min(1.0, max_side / max(original_width, original_height))
    if scale < 1:
        source = source.resize(
            (round(original_width * scale), round(original_height * scale))
        )
    pixels = np.asarray(source, dtype=np.float32) / 255.0
    tensor = torch.from_numpy(pixels.transpose(2, 0, 1).copy())
    # Inference mode avoids gradient storage because this path only predicts.
    with torch.inference_mode():
        output = model([tensor])[0]

    predictions = []
    for score, class_id, box in zip(
        output["scores"].cpu().tolist(),
        output["labels"].cpu().tolist(),
        output["boxes"].cpu().tolist(),
    ):
        if score < score_threshold:
            continue
        if class_id < 1 or class_id > len(classes):
            continue
        x0, y0, x1, y1 = [float(value) / scale for value in box]
        predictions.append({
            "class": classes[class_id - 1],
            "confidence": float(score),
            "bbox": [x0, y0, x1, y1],
            "location": [(x0 + x1) / 2, (y0 + y1) / 2],
        })
    return predictions
