"""Build the detector used by training, evaluation, and inference."""


def create_detector(class_count, min_size=640, max_size=1280):
    """Create the detector with the requested number of object classes."""
    try:
        from torchvision.models.detection import fasterrcnn_mobilenet_v3_large_fpn
    except ImportError as exc:
        raise RuntimeError(
            "Model training/inference needs PyTorch and torchvision. "
            "See the local AI training install instructions."
        ) from exc
    model = fasterrcnn_mobilenet_v3_large_fpn(
        weights=None,
        weights_backbone=None,
        num_classes=class_count + 1,
        min_size=min_size,
        max_size=max_size,
    )
    return model
