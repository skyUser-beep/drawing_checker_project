"""Load and run the local engineering-drawing image classifier."""

import json
import logging
import os
import pickle
from pathlib import Path

from .image_classification_dataset import CLASS_NAMES, image_to_tensor

IMAGE_SIZE = 128
ENGINEERING_THRESHOLD = 0.90
NON_ENGINEERING_THRESHOLD = 0.10
DEFAULT_MODEL_DIR = Path(__file__).resolve().parents[2] / "data" / "image_classifier"

_MODEL = None
_MODEL_PATH = None
_MODEL_INFO = None
_LOAD_ERROR = None
_LOGGER = logging.getLogger(__name__)


def create_image_classifier():
    """Build the small CNN used by local training and inference."""
    try:
        import torch.nn as nn
    except ImportError as exc:
        raise RuntimeError(
            "Image classification needs the optional CPU PyTorch packages."
        ) from exc

    class DrawingImageCNN(nn.Module):
        def __init__(self):
            super().__init__()
            self.features = nn.Sequential(
                nn.Conv2d(3, 16, kernel_size=3, padding=1),
                nn.BatchNorm2d(16),
                nn.ReLU(inplace=True),
                nn.MaxPool2d(2),
                nn.Conv2d(16, 32, kernel_size=3, padding=1),
                nn.BatchNorm2d(32),
                nn.ReLU(inplace=True),
                nn.MaxPool2d(2),
                nn.Conv2d(32, 64, kernel_size=3, padding=1),
                nn.BatchNorm2d(64),
                nn.ReLU(inplace=True),
                nn.MaxPool2d(2),
                nn.Conv2d(64, 96, kernel_size=3, padding=1),
                nn.BatchNorm2d(96),
                nn.ReLU(inplace=True),
                nn.AdaptiveAvgPool2d((1, 1)),
            )
            self.classifier = nn.Sequential(
                nn.Flatten(),
                nn.Dropout(p=0.25),
                nn.Linear(96, len(CLASS_NAMES)),
            )

        def forward(self, image):
            return self.classifier(self.features(image))

    return DrawingImageCNN()


def _resolve_checkpoint(checkpoint_path=None):
    if checkpoint_path is not None:
        path = Path(checkpoint_path).expanduser()
        if not path.is_file():
            raise FileNotFoundError(f"Image classifier checkpoint not found: {path}")
        return path.resolve()

    configured = os.environ.get("DC_IMAGE_CLASSIFIER")
    if configured:
        path = Path(configured).expanduser()
        if not path.is_file():
            raise FileNotFoundError(
                f"DC_IMAGE_CLASSIFIER checkpoint not found: {path}"
            )
        return path.resolve()

    pointer_path = DEFAULT_MODEL_DIR / "latest.json"
    if not pointer_path.is_file():
        return None
    pointer = json.loads(pointer_path.read_text(encoding="utf-8"))
    if not isinstance(pointer, dict):
        raise ValueError(f"Invalid image classifier pointer: {pointer_path}")
    checkpoint_name = pointer.get("checkpoint")
    if (
        not isinstance(checkpoint_name, str)
        or not checkpoint_name
        or Path(checkpoint_name).name != checkpoint_name
    ):
        raise ValueError(f"Invalid image classifier pointer: {pointer_path}")
    path = (DEFAULT_MODEL_DIR / checkpoint_name).resolve()
    if not path.is_file():
        raise FileNotFoundError(
            f"Checkpoint listed by {pointer_path} does not exist: {path}"
        )
    return path


def initialize_image_classifier(checkpoint_path=None):
    """Load a local checkpoint on CPU, or return ``None`` when none is configured."""
    global _MODEL, _MODEL_PATH, _MODEL_INFO, _LOAD_ERROR

    try:
        path = _resolve_checkpoint(checkpoint_path)
    except (OSError, TypeError, ValueError) as exc:
        _MODEL = None
        _MODEL_PATH = None
        _MODEL_INFO = None
        _LOAD_ERROR = str(exc)
        raise
    if path is None:
        _MODEL = None
        _MODEL_PATH = None
        _MODEL_INFO = None
        _LOAD_ERROR = (
            f"No local image classifier checkpoint was found in {DEFAULT_MODEL_DIR}."
        )
        return None
    if _MODEL is not None and _MODEL_PATH == path:
        _LOAD_ERROR = None
        return _MODEL_INFO

    _MODEL = None
    _MODEL_PATH = None
    _MODEL_INFO = None
    _LOAD_ERROR = None
    try:
        import torch
    except ImportError as exc:
        raise RuntimeError(
            "A local image classifier checkpoint exists, but PyTorch is not installed. "
            "Install the optional CPU packages from requirements-ai-training.txt."
        ) from exc

    try:
        checkpoint = torch.load(path, map_location="cpu", weights_only=True)
    except (
        EOFError,
        OSError,
        pickle.UnpicklingError,
        RuntimeError,
        ValueError,
    ) as exc:
        raise RuntimeError(
            f"Could not load image classifier checkpoint {path}: {exc}"
        ) from exc

    if not isinstance(checkpoint, dict):
        raise ValueError("Image classifier checkpoint must contain a dictionary.")
    if checkpoint.get("classes") != list(CLASS_NAMES):
        raise ValueError("Image classifier checkpoint has an unsupported class order.")
    if checkpoint.get("architecture") != "drawing_image_cnn_v1":
        raise ValueError("Image classifier checkpoint has an unsupported architecture.")
    image_size = checkpoint.get("image_size", IMAGE_SIZE)
    if image_size != IMAGE_SIZE:
        raise ValueError(
            f"Image classifier checkpoint uses unsupported image size: {image_size}."
        )
    engineering_threshold = checkpoint.get(
        "engineering_threshold", ENGINEERING_THRESHOLD
    )
    not_engineering_threshold = checkpoint.get(
        "not_engineering_threshold", NON_ENGINEERING_THRESHOLD
    )
    if (
        not isinstance(engineering_threshold, (int, float))
        or not isinstance(not_engineering_threshold, (int, float))
        or not 0 <= not_engineering_threshold < engineering_threshold <= 1
    ):
        raise ValueError(
            "Image classifier checkpoint has invalid confidence thresholds."
        )
    state_dict = checkpoint.get("state_dict")
    if not isinstance(state_dict, dict):
        raise ValueError("Image classifier checkpoint does not contain model weights.")

    model = create_image_classifier()
    try:
        model.load_state_dict(state_dict)
    except RuntimeError as exc:
        raise ValueError(
            "Image classifier checkpoint weights do not match its architecture."
        ) from exc
    model.to("cpu")
    model.eval()

    _MODEL = model
    _MODEL_PATH = path
    _MODEL_INFO = {
        "path": str(path),
        "version": str(checkpoint.get("version", "unknown")),
        "classes": list(CLASS_NAMES),
        "image_size": image_size,
        "engineering_threshold": float(engineering_threshold),
        "not_engineering_threshold": float(not_engineering_threshold),
    }
    _LOAD_ERROR = None
    return _MODEL_INFO


def initialize_image_classifier_safely(checkpoint_path=None):
    """Keep the application available when a local checkpoint cannot be loaded."""
    global _MODEL, _MODEL_PATH, _MODEL_INFO, _LOAD_ERROR

    try:
        return initialize_image_classifier(checkpoint_path)
    except (OSError, RuntimeError, TypeError, ValueError) as exc:
        _MODEL = None
        _MODEL_PATH = None
        _MODEL_INFO = None
        _LOAD_ERROR = str(exc)
        _LOGGER.exception(
            "Local image classifier checkpoint could not be loaded: %s", exc
        )
        return None


def classifier_available():
    """Return whether a local classifier has been loaded."""
    return _MODEL is not None


def classifier_unavailable_reason():
    """Explain why heuristic screening is being used instead of the model."""
    if _MODEL is not None:
        return None
    return _LOAD_ERROR or "No local image classifier checkpoint is configured."


def predict_image(image):
    """Return local class probabilities, or ``None`` when no checkpoint is loaded."""
    if _MODEL is None:
        return None
    try:
        import torch
    except ImportError as exc:
        raise RuntimeError(
            "The loaded image classifier cannot run because PyTorch is unavailable."
        ) from exc

    image_size = _MODEL_INFO["image_size"]
    tensor = image_to_tensor(image, image_size).unsqueeze(0)
    with torch.inference_mode():
        probabilities = torch.softmax(_MODEL(tensor), dim=1)[0].tolist()
    return {
        "engineering_probability": float(probabilities[0]),
        "not_engineering_probability": float(probabilities[1]),
        "engineering_threshold": _MODEL_INFO["engineering_threshold"],
        "not_engineering_threshold": _MODEL_INFO["not_engineering_threshold"],
        "version": _MODEL_INFO["version"],
    }
