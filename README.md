# Drawing Checker - AI-assisted mechanical drawing verification

Checks AutoCAD drawings (DXF, DWG via converter, PDF) for missing information, inconsistent
dimensions, manufacturing omissions and deviations from previously approved designs **before release**.
The tool recommends only. The responsible engineer reviews every finding and signs off.

## Features
| Area | What you get |
|---|---|
| Inputs | DXF (full CAD checks), DWG (via free ODA File Converter), PDF (text-layer + optional OCR), JPG/JPEG/PNG (OCR + scale-free image geometry) |
| Rule checks | title block fields (material, drawing no., revision, scale), units, general / individual tolerances, surface finish, heat treatment, GD&T presence, thread depth |
| Geometry checks | hole without diameter spec, dimension text that disagrees with geometry, duplicate dimensions, hole edge distance, symmetry hint |
| History | SQLite database of approved drawings; flags hole diameters / materials that differ from similar approved parts (never auto-replaces) |
| Review workflow | Accept / Reject / Corrected / N-A per finding, remembered N-A decisions, sign-off blocked while ERRORs are open |
| Interfaces | Desktop app (PySide6), Web app (FastAPI), CLI, batch folder mode (CSV summary), JSON export |
| Config | `config/standards.yaml`: categories (bracket, plate, shaft, gear, frame, default), regex, thresholds |
| Deploy | Windows .bat scripts, Dockerfile |

## Install (Windows)
Use **Python 3.11 or 3.12** (newer versions may lack wheels for PySide6/PyMuPDF).

    setup_windows.bat
    run_gui.bat          :: desktop app
    run_web.bat          :: web app at http://127.0.0.1:8000

Manual: `python -m venv venv`, activate, `pip install -r requirements-full.txt`.
Core only (no GUI/web/PDF): `pip install -r requirements.txt`.

## Command line
    python -m drawing_checker make-sample
    python -m drawing_checker check samples\bad.dxf --category bracket --out report.html --json report.json
    python -m drawing_checker check test_scan.jpg --category default --out image_report.html --json image_report.json
    python -m drawing_checker add-folder approved_dxfs --category bracket --db data\history.db
    python -m drawing_checker check new.dxf --category bracket --db data\history.db
    python -m drawing_checker batch C:\drawings --category plate --out-dir reports --db data\history.db
    python -m drawing_checker gui
    python -m drawing_checker web

## DWG files
Install the free **ODA File Converter** (opendesign.com). The tool auto-detects it, or set env var
`ODA_CONVERTER` to its .exe path. Without it, use AutoCAD: `SAVEAS` -> *AutoCAD 2018 DXF*.

## What your drawing must contain
- Title block text like `MATERIAL: Mild Steel`, `DRG NO: BRK-001`, `REV: 02`, `SCALE: 1:1`, `UNITS: mm`
  (aliases MATL, DWG #, PART NO also work; block ATTRIBs and neighbouring value cells are supported).
- Notes: `GENERAL TOLERANCE ISO 2768-m`, `SURFACE FINISH Ra 3.2`, heat treatment for shafts/gears.
- Real DIMENSION entities, holes as circles, part outline on layer `OUTLINE` (or `0`, `VISIBLE`;
  configurable in `standards.yaml`).

## Finding codes
    R001 title block field missing   R002 units missing         R003 tolerance incomplete
    R004 surface finish missing      R005 heat treatment        R006 no dimensions
    R007 thread depth missing        R008 no GD&T (shaft/gear)
    G001 hole without diameter spec  G002 dimension text overridden
    G003 duplicate dimension         G004 hole too close to edge   G005 holes not symmetric (hint)
    H001 hole diameter differs from similar approved parts   H002 material differs
    X001 input limitation (PDF / scanned / OCR)

## Developer guide

### Why the project exists

The checker helps engineers find incomplete or inconsistent drawing information
before release. It combines deterministic CAD extraction and configurable rules
with reviewable suggestions from local image-analysis tools. It does not approve
drawings: an engineer remains responsible for confirming findings and signing
off.

### End-to-end data flow

```text
CLI / Desktop GUI / Web upload
              |
              v
       engine.load_drawing
       /        |         \
      DXF     DWG->DXF    PDF / JPG / PNG
       |        |              |
       +--------+--------------+
                v
      Shared DrawingData record
                |
       +--------+---------+
       |                  |
  rules + CAD geometry  Local image analysis
       |                (OCR, dimensions, CV)
       +--------+---------+
                v
     Findings and suggestions
                |
     Preview / JSON / CSV / HTML
                |
      Engineer review + SQLite
```

DXF and DWG inputs use CAD entities for geometry checks. PDF text layers and
local OCR feed text-oriented checks; raster inputs additionally provide OCR
boxes and uncalibrated pixel geometry. Image-based detections are suggestions,
not exact measurements. The web and desktop interfaces use the same engine and
shared drawing data as the CLI.

### Folder purposes

| Path | Responsibility |
|---|---|
| `config/` | Standards categories, required annotations, tolerances, and geometry thresholds. |
| `drawing_checker/` | Application package: input adapters, shared models, validation, storage, interfaces, and output. |
| `drawing_checker/ai/` | Local OCR/image preprocessing, dimension parsing, geometry candidates, dataset tooling, training, and evaluation. |
| `tests/` | Pytest checks for core CAD, image/AI helpers, GUI, and web workflows. |
| `samples/` | Example drawings used for demos and manual checks. |
| `models/` | Destination for optional versioned locally trained model checkpoints. |
| `data/` | Local history/review databases and application-generated data. |

### Python file guide

#### Application package

| File | Purpose and main connections |
|---|---|
| `drawing_checker/__init__.py` | Package metadata and version; shared import root. |
| `drawing_checker/__main__.py` | Enables `python -m drawing_checker`; calls `cli.main`. |
| `drawing_checker/cli.py` | Parses check, batch, sample, history, GUI, and web commands; calls engine and output helpers. |
| `drawing_checker/models.py` | Shared `DrawingData`, `Finding`, text, geometry, and dimension records passed between extractors, rules, and interfaces. |
| `drawing_checker/engine.py` | Loads configuration and routes file types; combines extraction, rule checks, geometry checks, and optional history comparisons. |
| `drawing_checker/extractor.py` | Reads DXF entities, dimensions, title-block text, and drawing geometry into shared data. |
| `drawing_checker/converters.py` | Locates ODA File Converter and converts DWG files to DXF for the CAD extractor. |
| `drawing_checker/pdf_input.py` | Extracts PDF text/previews and image OCR, dimensions, and pixel geometry; returns `DrawingData`. |
| `drawing_checker/image_input.py` | Backward-compatible import of `extract_image` from `pdf_input`. |
| `drawing_checker/rules.py` | Runs configured title-block, units, tolerance, finish, thread, and annotation checks. |
| `drawing_checker/geometry.py` | Runs CAD-specific checks such as hole callouts, duplicate dimensions, and geometric consistency hints. |
| `drawing_checker/history.py` | Stores approved drawing features and compares current CAD data with similar references in SQLite. |
| `drawing_checker/review.py` | Persists review decisions, run status, remembered decisions, and sign-off in SQLite. |
| `drawing_checker/report.py` | Renders HTML reports and SVG CAD previews, including image overlays and interactive review controls. |
| `drawing_checker/export.py` | Serializes drawing results to JSON and batch summaries to CSV. |
| `drawing_checker/ui.py` | Shared HTML page shell, styles, and safe text escaping for web pages and reports. |
| `drawing_checker/gui.py` | PySide6 desktop workflow for loading drawings, viewing findings, recording decisions, exporting, and signing off. |
| `drawing_checker/webapp.py` | FastAPI upload, run, review, history, and sign-off routes; calls the shared engine and report. |
| `drawing_checker/sample.py` | Generates good or deliberately flawed DXF examples for demos and tests. |

#### Local AI and computer-vision package

| File | Purpose and main connections |
|---|---|
| `drawing_checker/ai/__init__.py` | Package boundary for optional local AI helpers. |
| `drawing_checker/ai/preprocessing.py` | Resizes/prepares local images for OCR while bounding inference resolution. |
| `drawing_checker/ai/ocr_engine.py` | Calls local Tesseract and returns recognized text with positions and confidence. |
| `drawing_checker/ai/dimension_parser.py` | Parses OCR text into dimension candidates and infers drawing units. |
| `drawing_checker/ai/dimension_association.py` | Finds nearby lines for dimension candidates and labels proximity-only matches conservatively. |
| `drawing_checker/ai/geometry_detector.py` | Uses OpenCV for scale-free line, circle, contour, repeated-feature, and symmetry candidates. |
| `drawing_checker/ai/dataset.py` | Initializes and validates YOLO-format annotations, creates group-aware splits, and loads training data. |
| `drawing_checker/ai/detection_model.py` | Builds the optional torchvision Faster R-CNN/MobileNetV3 detector without downloaded pretrained weights. |
| `drawing_checker/ai/symbol_detector.py` | Loads an explicitly configured local checkpoint and returns symbol detections. |
| `drawing_checker/ai/train.py` | Trains the optional detector and saves versioned checkpoints plus measured validation metrics. |
| `drawing_checker/ai/evaluate.py` | Evaluates a checkpoint on a selected data split and reports detection metrics. |

#### Tests and root utilities

| File | Purpose |
|---|---|
| `tests/test_checker.py` | Regression tests for DXF extraction, rules, title blocks, history, PDF, and CLI outputs. |
| `tests/test_ai.py` | Tests dimension parsing, OCR result flow, image geometry, dataset splits, associations, and metric calculations; does not establish model accuracy. |
| `tests/test_gui.py` | Offscreen PySide6 smoke test for loading a drawing and updating a review decision. |
| `tests/test_web.py` | HTTP-level tests for uploads, reports, review decisions, sign-off, and approved-history uploads. |
| `conftest.py` | Makes the project package importable during tests launched from the repository root. |
| `make_jpg.py` | Creates a clean raster example for manual OCR setup checks. |

### Important shared interfaces

| Interface | Role |
|---|---|
| `engine.load_drawing(path, cfg)` | Chooses the input adapter and returns normalized `DrawingData`. |
| `engine.verify(path, category, cfg, db_path, data)` | Runs the validation pipeline and returns drawing data, findings, and history-match count. |
| `models.DrawingData` | Carries extracted text, geometry, image preview, dimension candidates, and source metadata between modules. |
| `models.Finding` | Carries a finding code, severity, explanation, location/confidence, and review state to reports and interfaces. |
| `rules.run_rules(data, cfg, category)` / `geometry.run_geometry(data, cfg, category)` | Produce rule-based and CAD-geometry findings. |
| `pdf_input.extract_image(path)` / `pdf_input.extract_pdf(path)` | Convert raster/PDF inputs into the same shared drawing representation. |
| `review.ReviewStore` / `history.HistoryDB` | Separate persistence for engineer decisions and approved drawing references. |
| `report.build_html(...)` / `export.to_json(...)` / `export.to_csv(...)` | Present or serialize results for users and downstream review. |

### Dependencies and local development

- `requirements.txt` contains the core CAD checker and pytest.
- `requirements-full.txt` adds the desktop GUI, web server, PDF handling, OCR bindings, Pillow, and headless OpenCV.
- `requirements-ai-training.txt` is optional and contains PyTorch/torchvision for detector training or inference. On Windows, use the CPU wheel index shown in the training instructions below; no NVIDIA GPU is assumed.
- The Tesseract executable is a separate local application used by `pytesseract`. ODA File Converter is also a separate optional application for DWG conversion.
- No paid APIs or cloud AI services are required. The optional detector has no trained engineering weights bundled with the project.

For a full Windows setup, use the commands in [Install (Windows)](#install-windows). Run the test suite from the project root:

    python -m pytest

Run the desktop or web app using `run_gui.bat` / `run_web.bat`, or use the command-line examples above. For optional model preparation and training, follow [Local AI-assisted image analysis](#local-ai-assisted-image-analysis).

## REST API (web app)
    POST /check (multipart: file, category)  ->  redirect to /run/{id}
    GET  /api/run/{id}                       ->  findings JSON
    POST /api/run/{id}/finding/{index}       {"status": "accepted|rejected|corrected|not_applicable|open"}
    POST /api/run/{id}/signoff               {"engineer": "Name"}   (400 while ERRORs are open)

## Honest limitations
- Verified on generated sample drawings only. **Tune `standards.yaml` and title-block patterns on your real
  drawings first**; expect some false positives at the start.
- Text callouts (e.g. `Ø12`) are matched to holes by value, not by position.
- GD&T and tolerances are detected, not fully interpreted. PDFs get no geometry checks.
- DWG conversion depends on the external ODA File Converter and was not exercised in testing.
  Tesseract OCR was exercised on the bundled scan/example, but not validated for production
  drawings; install Tesseract locally. The web app has no login (run it on a trusted network).
- Not a substitute for engineering review. Final release is the engineer's decision.

## Local AI-assisted image analysis

JPG/JPEG/PNG processing is local. It uses Tesseract OCR with position/confidence data, parses
dimension candidates (linear, diameter, radius, and angular), and uses OpenCV to identify
pixel-based line, circle, contour, and repeated-circle candidates. Green/red preview boxes show
dimension text candidates by OCR confidence. Every extracted dimension is a reviewable suggestion;
low-confidence text is explicitly called out. OCR confidence is not engineering correctness.
Raster geometry has no calibrated scale and must not be used as an exact measurement. PDFs and
DXF/DWG keep their existing extraction paths.

### Local engineering-drawing image classifier

Image screening can use a locally trained CPU PyTorch classifier. It separates
engineering drawings from other images, then returns one of three outcomes:

- **Likely engineering drawing:** confidence is at least 0.90; image OCR and geometry analysis may continue.
- **Not an engineering drawing:** confidence is at most 0.10; drawing checks are stopped.
- **Uncertain:** scores between those thresholds are combined with independent OCR and geometry evidence;
  weak or conflicting evidence requires manual review, and drawing results are withheld.

These are conservative score thresholds, not calibrated guarantees. Without a
local checkpoint, the application uses the existing OCR/geometry evidence
heuristic and sends weak evidence to manual review. It does not claim that the
heuristic or an untrained model can reliably reject every unrelated image.
OCR failure alone does not reject a drawing, and text or geometry evidence
cannot override a confident classifier rejection. A missing or incompatible
checkpoint is reported with its discovery/load reason in the application log;
no untrained model is substituted.

Initialize the dataset folders and a `groups.csv` template:

    .\venv\Scripts\python.exe -m drawing_checker.ai.image_classification_dataset init C:\drawing_dataset

    C:\drawing_dataset\
        engineering\
            bracket\
            plate\
            shaft\
            gear\
            frame\
            scanned\
            annotated_screenshots\
            other\
        not_engineering\
            photographs\
            screenshots\
            documents\
            text_only\
            geometric_diagrams\
            other\
        groups.csv

Add JPG, JPEG, PNG, BMP, or TIFF images under the correct class folder.
Subfolders are optional categories; the first folder (`engineering` or
`not_engineering`) determines the binary label. Engineering examples should
cover bracket, plate, shaft, gear, frame, manufacturing, scanned, and annotated
drawings. Include negatives such as ordinary photographs, unrelated
screenshots and documents, text-only images, and geometric diagrams that are
not engineering drawings. Do not copy the same source drawing into both classes.

`groups.csv` is required. Add one row for every image, using paths relative to
the dataset root. Give every page, crop, alternate scan, and annotated version
from one original drawing the same group ID. Give each independent negative
source its own group ID. This keeps related material in a single split:

    image,group
    engineering/bracket/assembly_page_1.png,assembly_A
    engineering/bracket/assembly_page_2.png,assembly_A
    engineering/scanned/assembly_scan.png,assembly_A
    not_engineering/photographs/garden_001.jpg,garden_001
    not_engineering/geometric_diagrams/diagram_001.png,diagram_001

Never use a different group ID for another page or crop of the same source.
The validator rejects missing group rows, group IDs assigned to both classes,
corrupt images, and images outside the two labeled folders. It reports per-class
image/group counts, category counts, class imbalance, image dimensions, and
low-resolution warnings. Exact duplicate pixels are detected even when file
metadata or encoding differs; visually similar resized/cropped images still
need to be assigned the same group manually. Exact duplicates assigned the
same class and source group are listed and counted once; duplicates assigned
different groups or classes block validation so they cannot leak across splits.
Non-drawing review categories,
such as 3D CAD inspection screenshots, are kept outside the binary dataset
until explicitly approved for a binary label.

Before changing labels or source groups, generate a read-only inventory:

    .\venv\Scripts\python.exe -m drawing_checker.ai.image_classification_dataset summary C:\drawing_dataset

The summary reports physical and unique image counts, source groups, exact
duplicates, missing group rows, the independent-group deficit for each split,
and review-only CAD examples separately. It does not change dataset files or
labels.

Validate the dataset and create reproducible, group-aware splits:

    .\venv\Scripts\python.exe -m drawing_checker.ai.image_classification_dataset validate C:\drawing_dataset
    .\venv\Scripts\python.exe -m drawing_checker.ai.image_classification_dataset split C:\drawing_dataset --output C:\drawing_dataset\splits

Each class needs at least three independent source groups to populate train,
validation, and test. This is only a structural minimum that allows splitting;
it is not enough data to establish reliable model quality. Use many diverse,
independent drawings and non-drawings, and reserve representative unseen
examples for testing. Do not train until labels, groups, and class coverage
have been reviewed. The trainer uses CPU and random initialization; it does not
download pretrained weights. It selects a checkpoint using validation loss
and reports metrics on the held-out test split. Never tune thresholds or model
choices against the test split.

Once the dataset is sufficiently large and passes validation, training can be
started explicitly:

    .\venv\Scripts\python.exe -m drawing_checker.ai.train_image_classifier --dataset C:\drawing_dataset --splits C:\drawing_dataset\splits\splits.json --epochs 20 --batch-size 8

Versioned checkpoints and validation/test metrics are saved under
`data/image_classifier/`; `latest.json` selects the checkpoint loaded
automatically when the application starts. Set `DC_IMAGE_CLASSIFIER` to a
specific local checkpoint to override that default. Normal inference uses only
the local checkpoint and does not access the network.

PyTorch is optional and is not required for the existing heuristic fallback.
To install the existing optional CPU training dependencies on Windows:

    .\venv\Scripts\python.exe -m pip install --index-url https://download.pytorch.org/whl/cpu -r requirements-ai-training.txt

No classifier is included or claimed trained. Recognition quality remains
unknown until you train it on suitable real labeled images and evaluate it on
independent held-out drawings and non-drawings. Dataset preparation and
validation do not train a model.

Install the OCR program once on Windows:

    winget install -e --id UB-Mannheim.TesseractOCR

Then reopen the terminal. Tesseract is detected on `PATH` or in its standard Windows install
locations. If installed elsewhere, set `TESSERACT_CMD` to its executable. Python packages are
installed by `setup_windows.bat` / `requirements-full.txt`; OpenCV is CPU-only and headless.

### Model/library selection

- **Tesseract** remains the initial OCR engine because the project already uses it locally and it
  provides text boxes and confidence without a neural runtime. Engineering glyphs and dimension
  typography still require validation against your own scans.
- **OpenCV** performs deterministic, scale-free primitive detection. It does not interpret CAD
  semantics or promise exact measurements.
- **YOLO** is used as the annotation interchange format, not as the detector implementation.
  The optional detector uses torchvision Faster R-CNN/MobileNetV3 (BSD-licensed components)
  and starts from random weights to avoid downloading a generic model that is not validated for
  drawings. **Ultralytics** is not a dependency because its AGPL license may impose obligations
  for proprietary deployments.
- **PaddleOCR and EasyOCR** are not installed by default: both add another model/runtime and need
  a CPU and engineering-symbol benchmark before they can be chosen over this baseline.
- **Hugging Face models** are not required for this task; model sizes and licenses vary, and
  general document models are not presumed to recognize dimension lines or GD&T correctly.

The project does **not** contain a trained engineering drawing detector or claim any model
accuracy. A custom detector requires your own licensed, annotated drawings:

1. Install the optional CPU training packages (training may be slow on CPU):

       .\venv\Scripts\python.exe -m pip install --index-url https://download.pytorch.org/whl/cpu -r requirements-ai-training.txt

2. Initialize a dataset:

       .\venv\Scripts\python.exe -m drawing_checker.ai.dataset C:\drawing_dataset --init

3. Add JPG/JPEG/PNG files under `images/`. Annotate them with a **local** annotation tool that
   exports YOLO normalized boxes, storing matching `.txt` files under `labels/`. Each row is
   `class_id x_center y_center width height`, with coordinates in `[0, 1]`; an empty label file
   represents an image with no target objects. Edit `classes.txt` to match your annotation
   class order. The initialized examples include dimensions, arrows/lines, holes, slots,
   rectangles, and GD&T frames; only annotate classes you can label consistently.
4. Validate and split before training:

       .\venv\Scripts\python.exe -m drawing_checker.ai.dataset C:\drawing_dataset --output C:\drawing_dataset\splits
       .\venv\Scripts\python.exe -m drawing_checker.ai.train --dataset C:\drawing_dataset --splits C:\drawing_dataset\splits\splits.json --epochs 10 --batch-size 1
       .\venv\Scripts\python.exe -m drawing_checker.ai.evaluate --dataset C:\drawing_dataset --splits C:\drawing_dataset\splits\splits.json --checkpoint models\symbol_detector\drawing_symbols_vYYYYMMDD_HHMMSS.pt --split test

   If several images/pages come from the same drawing, add `groups.csv` with columns `image,group`
   (for example `images/sheet_1.png,assembly_A`) before splitting. A drawing group is kept entirely
   in one split to reduce train/test leakage.

Training saves a versioned checkpoint and measured validation metrics; evaluation writes
precision, recall, F1, mAP@0.5, per-class AP, and a confusion matrix. Keep separate drawings
(not crops/pages from the same source) in each split to avoid leakage. Start with a representative
labeled dataset and inspect the held-out test results before relying on predictions.

The detector is an optional PyTorch/torchvision Faster R-CNN with a MobileNetV3 backbone,
initialized without external pretrained weights and designed to run on CPU. To use a trained
checkpoint during JPG/JPEG/PNG checks, set `DC_SYMBOL_MODEL` to its path. No model is downloaded
at inference time. The existing GUI/web/CLI review actions apply to detected candidates; selecting
“Corrected” records the engineer's corrected reading. Tesseract, OpenCV, PyTorch, and torchvision
are local open-source dependencies; no paid or cloud AI API is called. Ultralytics is not included
because its AGPL licensing may not fit proprietary engineering deployments.
