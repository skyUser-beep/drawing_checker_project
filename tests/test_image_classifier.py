"""Tests for local engineering-drawing image classification."""

import json

import pytest

from drawing_checker.ai.image_classification_dataset import (
    CLASS_NAMES,
    initialize_dataset,
    load_split_manifest,
    split_dataset,
    summarize_dataset,
    validate_dataset,
)
from drawing_checker.ai import image_classifier, image_validator


def test_classification_dataset_validation_and_grouped_split(tmp_path):
    """Class folders split reproducibly without separating related pages."""
    Image = pytest.importorskip("PIL.Image")
    root = initialize_dataset(tmp_path / "dataset")
    rows = ["image,group"]
    for class_id, class_name in enumerate(CLASS_NAMES):
        for index in range(6):
            image_name = f"{class_name}/sheet_{index}.png"
            Image.new(
                "RGB",
                (160, 140),
                (class_id * 100, index * 20, 50),
            ).save(root / image_name)
            rows.append(f"{image_name},drawing_{class_name}_{index // 2}")
    (root / "groups.csv").write_text("\n".join(rows), encoding="utf-8")

    checked = validate_dataset(root)
    split_a = split_dataset(root, tmp_path / "split_a", seed=17)
    split_b = split_dataset(root, tmp_path / "split_b", seed=17)
    loaded = load_split_manifest(
        tmp_path / "split_a" / "splits.json",
        root,
    )

    assert checked["counts"] == {"engineering": 6, "not_engineering": 6}
    assert checked["group_counts"] == {"engineering": 3, "not_engineering": 3}
    assert split_a == split_b == loaded
    assignments = {
        image: split_name
        for split_name, images in split_a["splits"].items()
        for image in images
    }
    for class_name in CLASS_NAMES:
        for index in range(0, 6, 2):
            first = f"{class_name}/sheet_{index}.png"
            second = f"{class_name}/sheet_{index + 1}.png"
            assert assignments[first] == assignments[second]
        assert all(
            any(image.startswith(class_name + "/") for image in split_a["splits"][name])
            for name in ("train", "validation", "test")
        )


def test_classification_dataset_requires_both_labeled_classes(tmp_path):
    """An incomplete labeled dataset fails before a split can be made."""
    Image = pytest.importorskip("PIL.Image")
    root = initialize_dataset(tmp_path / "incomplete")
    for index in range(3):
        Image.new("RGB", (160, 140), (index * 50, 0, 0)).save(
            root / "engineering" / f"sheet_{index}.png"
        )

    with pytest.raises(ValueError, match="No supported images"):
        validate_dataset(root)


def test_classification_split_requires_three_independent_groups_per_class(
    tmp_path,
):
    """A split is refused when it cannot keep all three partitions independent."""
    Image = pytest.importorskip("PIL.Image")
    root = initialize_dataset(tmp_path / "small")
    rows = ["image,group"]
    for class_id, class_name in enumerate(CLASS_NAMES):
        for index in range(2):
            image_name = f"{class_name}/sheet_{index}.png"
            Image.new("RGB", (160, 140), (class_id * 100, index * 50, 0)).save(
                root / image_name
            )
            rows.append(f"{image_name},{class_name}_{index}")
    (root / "groups.csv").write_text("\n".join(rows), encoding="utf-8")

    with pytest.raises(ValueError, match="at least 3 are required") as error:
        split_dataset(root, tmp_path / "splits")
    assert "Unique image counts" in str(error.value)


def test_classification_manifest_rejects_paths_outside_dataset(tmp_path):
    """Split manifests cannot make training load images outside the dataset."""
    Image = pytest.importorskip("PIL.Image")
    root = initialize_dataset(tmp_path / "dataset")
    rows = ["image,group"]
    for class_id, class_name in enumerate(CLASS_NAMES):
        for index in range(3):
            image_name = f"{class_name}/sheet_{index}.png"
            Image.new("RGB", (160, 140), (class_id * 100, index * 50, 0)).save(
                root / image_name
            )
            rows.append(f"{image_name},{class_name}_{index}")
    (root / "groups.csv").write_text("\n".join(rows), encoding="utf-8")
    manifest_path = tmp_path / "splits" / "splits.json"
    split_dataset(root, manifest_path.parent)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["splits"]["train"][0] = "engineering/../../outside.png"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="must stay inside the dataset"):
        load_split_manifest(manifest_path, root)


def test_dataset_validation_detects_missing_labels_duplicates_and_corrupt_files(
    tmp_path,
):
    """Validation reports common labeling and file-integrity problems together."""
    Image = pytest.importorskip("PIL.Image")
    root = initialize_dataset(tmp_path / "dataset")
    rows = ["image,group"]
    for class_id, class_name in enumerate(CLASS_NAMES):
        for index in range(3):
            image_name = f"{class_name}/sample_{index}.png"
            Image.new(
                "RGB",
                (160, 140),
                (class_id * 100, index * 40, 20),
            ).save(root / image_name)
            rows.append(f"{image_name},{class_name}_{index}")

    duplicate = "engineering/bracket_duplicate.png"
    (root / duplicate).write_bytes(
        (root / "engineering" / "sample_0.png").read_bytes()
    )
    rows.append(f"{duplicate},engineering_0")
    corrupt = "not_engineering/corrupt.png"
    (root / corrupt).write_bytes(b"not an image")
    rows.append(f"{corrupt},corrupt_group")
    Image.new("RGB", (160, 140), "white").save(root / "unlabeled.png")
    (root / "groups.csv").write_text("\n".join(rows), encoding="utf-8")

    with pytest.raises(ValueError) as error:
        validate_dataset(root)

    message = str(error.value)
    assert "unlabeled.png" in message
    assert "Exact duplicate image content" in message
    assert "not_engineering/corrupt.png" in message


def test_duplicate_images_in_same_group_are_counted_once(tmp_path):
    """A same-source duplicate is reported but contributes one training sample."""
    Image = pytest.importorskip("PIL.Image")
    root = initialize_dataset(tmp_path / "dataset")
    rows = ["image,group"]
    for class_id, class_name in enumerate(CLASS_NAMES):
        for index in range(3):
            image_name = f"{class_name}/sample_{index}.png"
            Image.new("RGB", (160, 140), (class_id * 100, index * 40, 20)).save(
                root / image_name
            )
            rows.append(f"{image_name},{class_name}_{index}")
    alias = "engineering/sample_0_duplicate.png"
    (root / alias).write_bytes((root / "engineering" / "sample_0.png").read_bytes())
    rows.append(f"{alias},engineering_0")
    (root / "groups.csv").write_text("\n".join(rows), encoding="utf-8")

    report = validate_dataset(root)

    assert report["counts"] == {"engineering": 3, "not_engineering": 3}
    assert report["physical_counts"] == {"engineering": 4, "not_engineering": 3}
    assert report["duplicate_groups"] == [{
        "canonical": "engineering/sample_0.png",
        "duplicates": [alias],
        "group": "engineering_0",
    }]


def test_duplicate_images_assigned_to_different_groups_are_rejected(tmp_path):
    """An identical image cannot be split as if it were an independent source."""
    Image = pytest.importorskip("PIL.Image")
    root = initialize_dataset(tmp_path / "dataset")
    rows = ["image,group"]
    for class_id, class_name in enumerate(CLASS_NAMES):
        for index in range(3):
            image_name = f"{class_name}/sample_{index}.png"
            Image.new("RGB", (160, 140), (class_id * 100, index * 40, 20)).save(
                root / image_name
            )
            rows.append(f"{image_name},{class_name}_{index}")
    alias = "engineering/sample_0_duplicate.png"
    (root / alias).write_bytes((root / "engineering" / "sample_0.png").read_bytes())
    rows.append(f"{alias},unrelated_group")
    (root / "groups.csv").write_text("\n".join(rows), encoding="utf-8")

    with pytest.raises(ValueError, match="must use one source group and one class"):
        validate_dataset(root)


def test_dataset_validation_requires_group_labels_and_reports_category_folders(
    tmp_path,
):
    """Group IDs are mandatory and nested engineering categories are counted."""
    Image = pytest.importorskip("PIL.Image")
    root = initialize_dataset(tmp_path / "dataset")
    rows = ["image,group"]
    for class_id, class_name in enumerate(CLASS_NAMES):
        for index in range(3):
            category = "bracket" if class_name == "engineering" else "photographs"
            image_name = f"{class_name}/{category}/sample_{index}.png"
            (root / image_name).parent.mkdir(parents=True, exist_ok=True)
            Image.new("RGB", (160, 140), (class_id * 100, index * 50, 20)).save(
                root / image_name
            )
            rows.append(f"{image_name},{class_name}_{index}")
    groups_path = root / "groups.csv"
    groups_path.write_text("\n".join(rows), encoding="utf-8")

    checked = validate_dataset(root)

    assert checked["category_counts"]["engineering"] == {"bracket": 3}
    groups_path.unlink()
    with pytest.raises(ValueError, match="groups.csv is required"):
        validate_dataset(root)


def test_dataset_summary_is_read_only_and_reports_duplicates_groups_and_gaps(
    tmp_path,
):
    """The review summary counts unique pixels and group deficits without edits."""
    Image = pytest.importorskip("PIL.Image")
    root = initialize_dataset(tmp_path / "dataset")
    review_root = tmp_path / "image_classification_review"
    (review_root / "cad_inspection").mkdir(parents=True)

    positive = Image.new("RGB", (160, 140), "white")
    positive.save(root / "engineering" / "sheet.png")
    (root / "engineering" / "sheet-copy.png").write_bytes(
        (root / "engineering" / "sheet.png").read_bytes()
    )
    Image.new("RGB", (160, 140), "green").save(
        root / "not_engineering" / "garden.png"
    )
    Image.new("RGB", (160, 140), "gray").save(
        review_root / "cad_inspection" / "screenshot.png"
    )
    (root / "groups.csv").write_text(
        "image,group\n"
        "engineering/sheet.png,drawing_a\n"
        "engineering/sheet-copy.png,drawing_a\n"
        "not_engineering/garden.png,garden_a\n",
        encoding="utf-8",
    )
    (review_root / "groups.csv").write_text(
        "image,group,category\n"
        "cad_inspection/screenshot.png,cad_a,cad_inspection\n",
        encoding="utf-8",
    )
    before = {
        path: path.read_bytes()
        for path in (
            root / "groups.csv",
            review_root / "groups.csv",
        )
    }

    summary = summarize_dataset(root)

    assert summary["classes"]["engineering"] == {
        "file_count": 2,
        "unique_images": 1,
        "source_groups": 1,
        "missing_group_rows": 0,
        "additional_independent_groups_to_split": 2,
    }
    assert summary["classes"]["not_engineering"]["unique_images"] == 1
    assert summary["classes"]["not_engineering"]["source_groups"] == 1
    assert summary["duplicates"] == [{
        "canonical": "engineering/sheet-copy.png",
        "duplicates": ["engineering/sheet.png"],
        "groups": ["drawing_a"],
        "classes": ["engineering"],
    }]
    assert summary["review_categories"]["cad_inspection"] == {
        "file_count": 1,
        "unique_images": 1,
        "source_groups": 1,
        "included_in_binary_training": False,
    }
    assert summary["missing_samples"]
    assert all(path.read_bytes() == contents for path, contents in before.items())


def test_split_manifest_rejects_source_group_leakage(tmp_path):
    """The persisted split manifest proves each source stays in one partition."""
    Image = pytest.importorskip("PIL.Image")
    root = initialize_dataset(tmp_path / "dataset")
    rows = ["image,group"]
    for class_id, class_name in enumerate(CLASS_NAMES):
        for index in range(6):
            image_name = f"{class_name}/sample_{index}.png"
            Image.new("RGB", (160, 140), (class_id * 100, index * 20, 30)).save(
                root / image_name
            )
            rows.append(f"{image_name},{class_name}_{index // 2}")
    (root / "groups.csv").write_text("\n".join(rows), encoding="utf-8")

    manifest_path = tmp_path / "splits" / "splits.json"
    manifest = split_dataset(root, manifest_path.parent)
    train_image = manifest["splits"]["train"][0]
    validation_image = manifest["splits"]["validation"][0]
    manifest["groups"][validation_image] = manifest["groups"][train_image]
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="appears in more than one split"):
        load_split_manifest(manifest_path, root)


def test_image_validation_uses_conservative_classifier_thresholds(monkeypatch):
    """Classifier scores map to valid, rejected, or manual-review outcomes."""
    for score, expected in (
        (0.95, "likely_drawing"),
        (0.50, "needs_review"),
        (0.05, "not_engineering"),
    ):
        monkeypatch.setattr(
            "drawing_checker.ai.image_validator.predict_image",
            lambda image, probability=score: {
                "engineering_probability": probability,
                "engineering_threshold": 0.90,
                "not_engineering_threshold": 0.10,
                "version": "test",
            },
        )

        status, _, _ = image_validator.validate_drawing_image([], image=object())

        assert status == expected


def test_image_validation_uses_stage_one_heuristic_without_model(monkeypatch):
    """No local checkpoint preserves the existing evidence-based fallback."""
    monkeypatch.setattr(
        "drawing_checker.ai.image_validator.predict_image",
        lambda image: None,
    )
    texts = [
        "Drawing No: A-100 Material: Steel Scale: 1:1 Tolerance",
        "Ø20",
    ]

    status, _, _ = image_validator.validate_drawing_image(texts)

    assert status == "likely_drawing"
    assert image_validator.validate_drawing_image([], {})[0] == "insufficient_evidence"


def test_uncertain_classifier_uses_ocr_and_geometry_as_independent_evidence(
    monkeypatch,
):
    """Strong drawing evidence can resolve an uncertain model score."""
    monkeypatch.setattr(
        image_validator,
        "predict_image",
        lambda image: {
            "engineering_probability": 0.5,
            "engineering_threshold": 0.90,
            "not_engineering_threshold": 0.10,
            "version": "test",
        },
    )
    texts = [
        "Drawing No A-100 Material Steel Scale 1:1 Tolerance",
        "Ø20",
    ]
    geometry = {"lines": [{}] * 20, "rectangles": [{}] * 2}

    status, message, score = image_validator.validate_drawing_image(
        texts, geometry, image=object()
    )

    assert status == "likely_drawing"
    assert "independent OCR and geometry" in message
    assert score == 0.5


def test_confident_classifier_decisions_are_not_overruled_by_ocr(monkeypatch):
    """Confident visual decisions remain independent of noisy OCR and geometry."""
    monkeypatch.setattr(
        image_validator,
        "predict_image",
        lambda image: {
            "engineering_probability": 0.05,
            "engineering_threshold": 0.90,
            "not_engineering_threshold": 0.10,
            "version": "test",
        },
    )
    texts = [
        "Drawing No A-100 Material Steel Scale 1:1 Tolerance",
        "Ø20",
    ]
    geometry = {"lines": [{}] * 30, "rectangles": [{}] * 3}

    status, _, score = image_validator.validate_drawing_image(
        texts, geometry, image=object()
    )

    assert status == "not_engineering"
    assert score == 0.05


def test_confident_positive_classifier_does_not_require_ocr(monkeypatch):
    """A genuine drawing is not rejected solely because OCR failed."""
    monkeypatch.setattr(
        image_validator,
        "predict_image",
        lambda image: {
            "engineering_probability": 0.95,
            "engineering_threshold": 0.90,
            "not_engineering_threshold": 0.10,
            "version": "test",
        },
    )

    status, _, _ = image_validator.validate_drawing_image([], image=object())

    assert status == "likely_drawing"


def test_geometry_without_technical_text_only_requests_review(monkeypatch):
    """Geometric patterns alone cannot positively classify a random photograph."""
    monkeypatch.setattr(image_validator, "predict_image", lambda image: None)
    geometry = {
        "lines": [{}] * 100,
        "rectangles": [{}] * 5,
        "parallel_line_pairs": [{}] * 20,
        "perpendicular_line_pairs": [{}] * 20,
        "repeated_circle_groups": [{}],
    }

    status, _, _ = image_validator.validate_drawing_image([], geometry)

    assert status == "needs_review"


def test_missing_classifier_is_explicit_in_fallback_message(monkeypatch):
    """Heuristic decisions disclose that no trained classifier was used."""
    monkeypatch.setattr(
        image_validator,
        "predict_image",
        lambda image: None,
    )
    monkeypatch.setattr(
        image_validator,
        "classifier_unavailable_reason",
        lambda: "No local image classifier checkpoint was found.",
    )

    _, message, _ = image_validator.validate_drawing_image([], image=object())

    assert "Trained classifier unavailable" in message
    assert "heuristic screening only" in message


def test_classifier_checkpoint_loads_and_predicts_locally(tmp_path, monkeypatch):
    """A local checkpoint can be loaded and used without network access."""
    torch = pytest.importorskip("torch")
    Image = pytest.importorskip("PIL.Image")
    model = image_classifier.create_image_classifier()
    checkpoint_dir = tmp_path / "image_classifier"
    checkpoint_dir.mkdir()
    checkpoint_path = checkpoint_dir / "checkpoint.pt"
    torch.save({
        "architecture": "drawing_image_cnn_v1",
        "version": "test-v1",
        "classes": list(CLASS_NAMES),
        "image_size": image_classifier.IMAGE_SIZE,
        "engineering_threshold": image_classifier.ENGINEERING_THRESHOLD,
        "not_engineering_threshold": image_classifier.NON_ENGINEERING_THRESHOLD,
        "state_dict": model.state_dict(),
    }, checkpoint_path)
    (checkpoint_dir / "latest.json").write_text(
        '{"checkpoint": "checkpoint.pt"}',
        encoding="utf-8",
    )
    monkeypatch.delenv("DC_IMAGE_CLASSIFIER", raising=False)
    monkeypatch.setattr(image_classifier, "DEFAULT_MODEL_DIR", checkpoint_dir)
    monkeypatch.setattr(image_classifier, "_MODEL", None)
    monkeypatch.setattr(image_classifier, "_MODEL_PATH", None)
    monkeypatch.setattr(image_classifier, "_MODEL_INFO", None)
    monkeypatch.setattr(image_classifier, "_LOAD_ERROR", None)

    info = image_classifier.initialize_image_classifier()
    prediction = image_classifier.predict_image(
        Image.new("RGB", (200, 100), "white")
    )

    assert info["version"] == "test-v1"
    assert prediction["version"] == "test-v1"
    assert 0.0 <= prediction["engineering_probability"] <= 1.0
    assert 0.0 <= prediction["not_engineering_probability"] <= 1.0
    assert prediction["engineering_probability"] + prediction["not_engineering_probability"] == pytest.approx(1.0)


def test_invalid_checkpoint_keeps_classifier_unavailable_with_reason(
    tmp_path, monkeypatch, caplog
):
    """A corrupt local checkpoint falls back safely and keeps the cause visible."""
    checkpoint_path = tmp_path / "corrupt.pt"
    checkpoint_path.write_bytes(b"not a PyTorch checkpoint")
    monkeypatch.setenv("DC_IMAGE_CLASSIFIER", str(checkpoint_path))
    monkeypatch.setattr(image_classifier, "_MODEL", None)
    monkeypatch.setattr(image_classifier, "_MODEL_PATH", None)
    monkeypatch.setattr(image_classifier, "_MODEL_INFO", None)
    monkeypatch.setattr(image_classifier, "_LOAD_ERROR", None)

    info = image_classifier.initialize_image_classifier_safely()

    assert info is None
    assert not image_classifier.classifier_available()
    assert "Could not load image classifier checkpoint" in (
        image_classifier.classifier_unavailable_reason()
    )
    assert image_classifier.classifier_unavailable_reason() in caplog.text


def test_missing_classifier_checkpoint_reports_discovery_location(
    tmp_path, monkeypatch
):
    """A missing default checkpoint explains the directory inference searched."""
    monkeypatch.delenv("DC_IMAGE_CLASSIFIER", raising=False)
    monkeypatch.setattr(image_classifier, "DEFAULT_MODEL_DIR", tmp_path / "models")
    monkeypatch.setattr(image_classifier, "_MODEL", None)
    monkeypatch.setattr(image_classifier, "_MODEL_PATH", None)
    monkeypatch.setattr(image_classifier, "_MODEL_INFO", None)
    monkeypatch.setattr(image_classifier, "_LOAD_ERROR", None)

    assert image_classifier.initialize_image_classifier_safely() is None
    assert not image_classifier.classifier_available()
    assert str(tmp_path / "models") in image_classifier.classifier_unavailable_reason()


def test_incompatible_checkpoint_is_rejected_with_specific_reason(
    tmp_path, monkeypatch, caplog
):
    """A checkpoint with incompatible classes does not silently become active."""
    torch = pytest.importorskip("torch")
    model = image_classifier.create_image_classifier()
    checkpoint_path = tmp_path / "incompatible.pt"
    torch.save({
        "architecture": "drawing_image_cnn_v1",
        "classes": ["not_engineering", "engineering"],
        "image_size": image_classifier.IMAGE_SIZE,
        "state_dict": model.state_dict(),
    }, checkpoint_path)
    monkeypatch.setenv("DC_IMAGE_CLASSIFIER", str(checkpoint_path))
    monkeypatch.setattr(image_classifier, "_MODEL", None)
    monkeypatch.setattr(image_classifier, "_MODEL_PATH", None)
    monkeypatch.setattr(image_classifier, "_MODEL_INFO", None)
    monkeypatch.setattr(image_classifier, "_LOAD_ERROR", None)

    assert image_classifier.initialize_image_classifier_safely() is None
    assert "unsupported class order" in image_classifier.classifier_unavailable_reason()
    assert "unsupported class order" in caplog.text


def test_model_rejection_gates_ocr_and_geometry(tmp_path, monkeypatch):
    """A confident model rejection returns before OCR or geometry extraction."""
    Image = pytest.importorskip("PIL.Image")
    image_path = tmp_path / "photo.png"
    Image.new("RGB", (80, 60), "white").save(image_path)
    monkeypatch.setattr("drawing_checker.pdf_input.classifier_available", lambda: True)
    monkeypatch.setattr(
        "drawing_checker.pdf_input.validate_drawing_image",
        lambda texts, geometry=None, image=None: (
            "not_engineering",
            "Confident model rejection.",
            0.02,
        ),
    )
    monkeypatch.setattr(
        "drawing_checker.pdf_input.recognize_text",
        lambda image: pytest.fail("OCR should not run after classifier rejection"),
    )
    monkeypatch.setattr(
        "drawing_checker.pdf_input.analyze_image",
        lambda image: pytest.fail("Geometry should not run after classifier rejection"),
    )

    from drawing_checker.pdf_input import extract_image

    data = extract_image(str(image_path))

    assert not data.texts
    assert not data.image_geometry
    assert any("Image validation: not_engineering" in note for note in data.notes)


def test_model_acceptance_continues_when_ocr_fails(tmp_path, monkeypatch):
    """A confident drawing classification does not depend on OCR succeeding."""
    Image = pytest.importorskip("PIL.Image")
    image_path = tmp_path / "drawing.png"
    Image.new("RGB", (120, 80), "white").save(image_path)
    monkeypatch.setattr("drawing_checker.pdf_input.classifier_available", lambda: True)
    monkeypatch.setattr(
        image_validator,
        "predict_image",
        lambda image: {
            "engineering_probability": 0.95,
            "engineering_threshold": 0.90,
            "not_engineering_threshold": 0.10,
            "version": "test",
        },
    )

    def missing_ocr(_image):
        raise RuntimeError("Tesseract is unavailable")

    monkeypatch.setattr("drawing_checker.pdf_input.recognize_text", missing_ocr)
    monkeypatch.setattr("drawing_checker.pdf_input.analyze_image", lambda image: {})

    from drawing_checker.pdf_input import extract_image
    from drawing_checker.engine import load_config, verify

    data = extract_image(str(image_path))
    _, findings, _ = verify(
        str(image_path), cfg=load_config(), data=data
    )

    assert any("Image validation: likely_drawing" in note for note in data.notes)
    assert any("OCR unavailable" in note for note in data.notes)
    assert not data.texts
    assert not any(finding.code == "IMG001" for finding in findings)
