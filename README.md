
# Drawing Checker

Drawing Checker is a local Python application for checking mechanical drawing files and organizing human review. It extracts drawing information, applies configured rules, presents findings, and can compare DXF-derived features with approved references.

The application is an aid to engineering review, not a design authority. Findings and OCR/model outputs need to be verified against the source drawing by a responsible engineer.

## What it does

- Reads DXF directly and DWG via the external ODA File Converter.
- Extracts PDF text and previews; uses OCR for pages without a text layer.
- Screens raster images, reads text with local Tesseract OCR, and detects pixel-level geometry candidates.
- Runs title-block, units, tolerance, manufacturing-note, and callout checks across the supported inputs where the required extracted evidence is available.
- Runs CAD dimension and geometry rules for DXF input (including DWG converted to DXF).
- Produces HTML reports, optional JSON results, and batch CSV summaries.
- Provides a PySide6 desktop interface, a FastAPI web application, and a command-line interface.
- Stores web review runs and approved drawing features in local SQLite databases.

The app's “AI” capabilities are optional local models that must be trained and supplied by the user. Without an image-classifier checkpoint, image screening uses heuristic evidence from OCR text and detected geometry; it is not a trained model.

## Supported inputs and categories

| Input | Processing |
|---|---|
| `.dxf` | CAD entity, dimension, text, and geometry extraction; configured rules and geometry checks |
| `.dwg` | Converted to DXF by ODA File Converter, then processed as DXF |
| `.pdf` | Page-aware text extraction and preview; OCR on pages without extractable text when Tesseract is available |
| `.jpg`, `.jpeg`, `.png`, `.tif`, `.tiff`, `.bmp` | Image screening, OCR and pixel-based geometry candidates; no CAD-scale geometry validation |

Part categories are `bracket`, `plate`, `shaft`, `gear`, `frame`, and `default` (shown as General in the interfaces). Category requirements are in `config/standards.yaml`.

## Processing and validation

### Extraction by format

DXF extraction reads supported CAD entities, dimensions, text, title-block attributes, units, and configured outline geometry. DWG is converted to DXF before using that path. PDF input extracts text from every page and stores page-local coordinates in top-left PDF points, applying page rotation. The first page is included in the run payload; other pages are rendered on demand at a bounded preview size. OCR coordinates are scaled back to page points. PDF processing does not recover calibrated CAD geometry.

Raster processing prepares the image for OCR, combines configurable Tesseract passes, retains text locations and OCR confidence, parses dimension-like text, and uses OpenCV to produce lines, circles, contours, and relationship candidates in pixel coordinates. Text-to-line links are proximity candidates; weak or ambiguous matches remain flagged for manual review.

Raster geometry is not calibrated to drawing units. Image-derived dimension values and symbols are suggestions to inspect, not measured engineering facts. The image screening gate can stop normal checks and request manual review. An engineer may explicitly confirm an uncertain image as a 2D drawing in the React web workflow; that override is recorded by name. Images selected as “CAD inspection” are routed to separate manual review and do not receive 2D drawing checks or sign-off.

### Configured drawing rules

The following checks are implemented in `drawing_checker/rules.py`. Severity is the default severity assigned to each finding.

| Code | Severity | Check |
|---|---|---|
| R001 | ERROR | A required title-block field is missing. The default required fields are material, drawing number, revision, and scale. |
| R002 | ERROR | Units are not recognized as an allowed unit (default: mm or inch). |
| R003 | WARNING | A category requiring general tolerances has neither a matching general-tolerance note nor an individually toleranced dimension. |
| R004 | WARNING | A category requiring surface finish has no matching surface-finish note. |
| R005 | WARNING | A category requiring heat treatment has no matching heat-treatment note. |
| R006 | ERROR | A DXF contains no DIMENSION entities. |
| R007 | WARNING | A recognized thread callout has no depth or through indication (external unified thread classes are excluded). |
| R008 | WARNING | A category requiring GD&T has no feature-control-frame entity or recognized GD&T symbol in the extracted text. |
| R009 | WARNING | A counterbore callout has no depth or through indication. |
| R010 | WARNING | A countersink callout has no angle. |
| R011 | WARNING | For PDF or image input, none of the required title-block fields could be read; this replaces multiple identical missing-field errors. |
| R012 | WARNING | A counterbore callout has no explicit diameter notation. |
| R013 | WARNING | A countersink callout has no explicit diameter notation. |
| R014 | WARNING | A tapped/threaded-hole callout has no supported thread size designation. |

These are pattern- and extraction-based checks. A text match does not establish that the note is technically correct.

### Dimension completeness checks

The DXF-only dimension checks use D001–D006. D001 looks for overall X/Y size coverage; D002 suggests review only for outline arcs joined to straight outline geometry; D003 reviews substantial angled outline edges not otherwise located or annotated; D004 checks displayed linear chains against an overall value and accounts for explicit tolerances; D005 compares quantity callouts with same-diameter circles; and D006 suggests review when a hole centre has no horizontal/vertical dimension endpoint matching its corresponding coordinate. Shared datum/projected-coordinate dimensions are considered as evidence, but the result remains a review suggestion because coordinate alignment alone cannot prove design intent. Circular features are not proven to be holes from geometry alone, so uncertain cases remain suggestions or warnings for engineer review. G001 remains the only per-circle missing-diameter finding.

Optional `phase1_checks` booleans in `config/standards.yaml` control these checks without changing old configuration files. Omitted values default to enabled. Use `match_tolerance` and `angle_tolerance_degrees` for the existing drawing-unit and angular matching thresholds.

DXF datum-reference extraction also records an explicit `LEADER` association to a `TOLERANCE` entity when present. Its arrow point is matched only against supported extracted geometry; the report exposes the leader, target handle, relationship evidence, and ambiguous/unresolved status. These are review candidates, not confirmed datum-to-feature constraints. OCR/text-only datum references remain unlinked, and every candidate requires engineer verification.

### CAD geometry checks

The geometry rules below run for DXF data, including DWG converted to DXF. They are based on extracted entities and tolerances in the YAML configuration; a detected condition may be intentional. The codes marked with * have the caveats described below the table.

| Code | Severity | Check |
|---|---|---|
| G001 | ERROR | A detected circle has no linked diameter/radius dimension or matching diameter callout. |
| G002 | ERROR | Numeric dimension text override does not match the extracted geometric measurement. |
| G003 | WARNING | Duplicate dimension of the same type is attached to the same feature points. |
| G004 | WARNING | A detected circle is closer to the drawing bounding-box edge than the category's configured diameter factor. |
| G005 | SUGGESTION | Two circles on one line have unequal left and right margins; review symmetry if it is a design requirement. |
| G006 | WARNING | Configured outline geometry has unconnected endpoints. |
| G007 | WARNING | Duplicate line segments on the same layer. |
| G008 | WARNING | Partially overlapping, collinear line segments on the same layer. |
| G009 | WARNING | A line is zero-length or at/below the configured short-line threshold. |
| G010 | SUGGESTION | A line on a configured outline layer appears isolated from other outline geometry. |
| G011 | WARNING | Duplicate straight polyline geometry on the same layer. |
| G012 | WARNING | Duplicate arc geometry on the same layer. |
| G013 | WARNING | Duplicate circles on the same layer. |
| G014 | SUGGESTION | Circumferences of distinct circles on the same layer intersect. |
| G015 | WARNING | Duplicate POINT entities on the same layer. |
| G016 | WARNING | Duplicate text content at nearly the same position on the same layer. |
| G017 | SUGGESTION | Overlapping OCR text boxes. |
| G018 | SUGGESTION | A model-space text insertion point falls outside the configured outline bounding box. |
| G019 | WARNING | Linear dimensions on the same feature points report conflicting measurements. |
| G020 | WARNING | Rendered dimension annotation boxes overlap. |
| G021 | SUGGESTION | A rendered dimension annotation extends outside the configured outline bounding box. |
| G022 | SUGGESTION | A model-space dimension has no readable rendered annotation text. |
| G023 | SUGGESTION | A supported model-space dimension has no finite geometric measurement. |
| G024 | WARNING | A linear dimension measurement differs from the projected distance between its feature points. |
| G025 | WARNING | A DXF DIMENSION entity was skipped during extraction because its data was invalid or unsupported. |
| G026 | WARNING | A straight polyline self-intersects. |
| G027 | WARNING | A straight polyline contains a zero-length or very short segment. |
| G028 | WARNING | A polyline has identical consecutive vertices. |
| G029 | WARNING | A closed polyline has fewer than three distinct vertices. |
| G030 | WARNING | A polyline has repeated non-consecutive vertices. |
| G031 | WARNING | A closed straight polyline has zero or near-zero enclosed area. |
| G032 | WARNING | A polyline has non-finite vertex coordinates or bulge values. |
| G033 | SUGGESTION | Non-consecutive vertices of a straight polyline are closer than the configured match tolerance. |
| G034 | SUGGESTION | Consecutive straight polyline segments turn by no more than one degree. |
| G035 | SUGGESTION | Straight polyline segment lengths have an extreme ratio (at least 100:1). |
| G036 | SUGGESTION | A closed straight polyline has an unusually small area-to-bounding-box-area ratio (at most 0.001). |
| G037 | SUGGESTION | An open straight polyline path is at least ten times its bounding-box diagonal. |
| G038 | SUGGESTION | An open polyline's endpoints are within the configured match tolerance. |
| G039 | SUGGESTION | A polyline exceeds the configured maximum vertex count (default 100). |
| G040 | SUGGESTION | A straight polyline segment is at least 20 times the median segment length. |
| G041 | SUGGESTION | A closed polyline has an unusually high compactness ratio. |

* **G017 is not currently emitted by the normal application pipeline.** Its helper only handles raster input, but the engine calls the geometry checker only for DXF input.

Several polyline-shape checks explicitly skip curved polylines because the calculation uses straight vertex segments. G004, G006, G010, G018, and G021 depend on outline/bounding-box data or configured outline layers. These findings do not establish design intent or manufacturing suitability.

### Finding severity and other finding codes

- **ERROR** findings are blocking only while their review status is open.
- **WARNING** findings flag a condition that needs attention; they do not by themselves block sign-off.
- **SUGGESTION** findings are review prompts or candidate detections.

Raster screening and parsing can also emit `IMG001` (screening/manual review warning), `IMG002` (a named manual confirmation suggestion), `AI001` (OCR dimension candidate), `AI003` (unclear image dimension association), and `AI002` (optional model symbol candidate). `CAD001` identifies the separate CAD-inspection image workflow. `X001` carries an input/extraction limitation note; it is a warning for notes beginning with “Scanned” and a suggestion for the other supported input/OCR notes.

### Drawing categories and standards

`config/standards.yaml` contains the required title-block labels, allowed units, regular expressions, geometric tolerances, outline layers, category requirements, and history-comparison settings. The checked-in defaults require:

| Category | General tolerance | Surface finish | Heat treatment | GD&T | Hole edge factor |
|---|---:|---:|---:|---:|---:|
| bracket | Yes | Yes | No | No | 1.5 × diameter |
| plate | Yes | Yes | No | No | 1.5 × diameter |
| shaft | Yes | Yes | Yes | Yes | 0 |
| gear | Yes | Yes | Yes | Yes | 0 |
| frame | Yes | No | No | No | 1.5 × diameter |
| default (General) | Yes | No | No | No | 0 |

The edge factor is a configured heuristic against the extracted drawing bounding box, not a standards certification.

Tolerance comparison precedence is the most-specific matching decimal-place tier, then one unambiguous numeric general tolerance, then one configured standard/class table. Competing broad general statements or conflicting values for the same decimal tier produce T005 and are not used to infer T004. A custom standard can be added under `general_tolerance_standards` with a regex whose first capture group is its class and a `table_key` referencing a table with `ranges` and one value list per class. Configure and verify the table against the organization's controlled standard; the checker does not certify standards compliance. Existing configurations without `general_tolerance_standards` retain the ISO 2768-1 fallback.

Datum labels and feature-control-frame references are exported as explicit text candidates with source evidence. Their relation to a physical feature remains unverified unless an engineer confirms it.

## OCR and optional local models

Tesseract OCR is run locally. The default OCR strategy combines multiple preprocessing/segmentation passes; `fast` selects a single pass. OCR output includes confidence and location data, and dimension parsing returns candidates for review.

Image screening has two possible evidence sources:

1. **Heuristic screening:** OCR vocabulary/dimension evidence combined with pixel geometry evidence. This runs when no trained image classifier is available. It is not machine learning.
2. **Optional trained image classifier:** A locally trained PyTorch CNN can classify an image as engineering, non-engineering, or uncertain. Its default thresholds are at least 0.90 for engineering and at most 0.10 for non-engineering; the range between them is uncertain. Thresholds are screening choices, not accuracy guarantees.

The repository does not include a trained image-classifier checkpoint or symbol-detector checkpoint. The optional symbol detector is trained locally from annotated data; if configured, its detections are suggestions. Neither model's predictions should be treated as verified drawing facts.

### OCR settings (PowerShell)

Set these in the same PowerShell session before launching the application:

```powershell
$env:DC_OCR_STRATEGY = "fast"  # ensemble is the default
$env:DC_OCR_PASSES = "1:none:11,1:otsu:12"
$env:DC_OCR_REGIONS = "auto"  # on, off, or auto
```

In `auto` mode, the extra text-region OCR pass is used for images whose smaller side is no more than 500 pixels.

### Optional image-classifier training

The dataset tooling supports initialization, validation, summary, and grouped train/validation/test splits. Each class needs at least three independent source groups to populate all three splits. The supplied seed script copies the small benchmark's engineering images into a dataset; it deliberately does not create non-engineering examples. Add representative images from both classes and group related images from the same original drawing together before training.

```powershell
python scripts\seed_classifier_dataset.py --dataset C:\drawing_dataset
python -m drawing_checker.ai.image_classification_dataset validate C:\drawing_dataset
python -m drawing_checker.ai.image_classification_dataset split C:\drawing_dataset --output C:\drawing_dataset\splits
python -m drawing_checker.ai.train_image_classifier --dataset C:\drawing_dataset --splits C:\drawing_dataset\splits\splits.json --epochs 20 --batch-size 8
```

By default, the classifier writes versioned checkpoints and a `latest.json` pointer under `data/image_classifier`. To select a checkpoint explicitly:

```powershell
$env:DC_IMAGE_CLASSIFIER = "C:\path\to\checkpoint.pt"
```

### Optional symbol-detector training

The local detector uses torchvision Faster R-CNN with a MobileNetV3 backbone. It requires user-supplied image annotations in YOLO normalized-box format and class names in `classes.txt`.

```powershell
python -m drawing_checker.ai.dataset C:\symbol_dataset --init
# Add images under images\ and matching label files under labels\.
python -m drawing_checker.ai.dataset C:\symbol_dataset --output C:\symbol_dataset\splits
python -m drawing_checker.ai.train --dataset C:\symbol_dataset --splits C:\symbol_dataset\splits\splits.json --epochs 10 --batch-size 1
python -m drawing_checker.ai.evaluate --dataset C:\symbol_dataset --splits C:\symbol_dataset\splits\splits.json --checkpoint C:\path\to\drawing_symbols_vYYYYMMDD_HHMMSS.pt --split test
$env:DC_SYMBOL_MODEL = "C:\path\to\checkpoint.pt"
```

Use independent held-out data to evaluate any locally trained model. A checkpoint trained on the small sample set is not included.

### OCR benchmark

The benchmark compares OCR text recall, title-block extraction, dimension candidates, image validation, and configured rule expectations against the labelled images in `benchmarks/reference_drawings`. The current reference set contains four images; results are a small regression check, not a general accuracy claim.

```powershell
python -m drawing_checker.ai.benchmark benchmarks/reference_drawings
python -m drawing_checker.ai.benchmark benchmarks/reference_drawings --json results.json --min-text-recall 0.6
```

## Approved drawing history

History comparison applies to DXF-derived data only. It stores a feature summary (bounding-box dimensions, circle diameters and layout, dimension patterns, units, and material) in SQLite. Candidate references must have the same category and both bounding-box dimensions within the configured relative size tolerance; when the current drawing has a unit value, reference units must match it. Candidates are ranked by size difference, normalized pairwise distances between extracted circular-entity centers, and dimension-type/tolerance-count differences when those features are available. Circle diameter and material are checked for deviations after retrieval; they are not similarity-ranking inputs. The defaults select up to five references, require at least three similar approved drawings before reporting differences, and use a 25% size tolerance.

HTML, PDF, and web review reports show each retrieved reference with a heuristic 0–100 ranking score and the size, circular-layout, and dimension-pattern difference signals. The score is a rank aid, not a probability, confidence value, or approval decision; missing signals are shown as not compared.

Once enough references are available, the checker can suggest `H001` when a hole diameter does not occur in the similar references, or `H002` when the material differs. These are suggestions only: history comparison never replaces values or auto-corrects a drawing. Saved revision labels are immutable: repeating the same revision with identical features is idempotent, while different features for an existing label are rejected without replacing the stored record.

Add a reviewed DXF-derived drawing to the history database from the CLI:

```powershell
python -m drawing_checker add-approved C:\drawings\BRK-001.dxf --id BRK-001 --category bracket --db data\history.db
```

The web history library accepts DXF files and supports listing and removing reference entries. Only drawings that have actually been approved should be added. An existing approved drawing ID cannot be silently replaced by a later import; the API returns a conflict and preserves the stored record.

## Review, reports, and sign-off

The web application stores runs, findings, decisions, and sign-off records in SQLite under `data/` by default. Findings can be accepted, rejected, marked corrected with a note, marked not applicable, or reopened. A not-applicable decision can be remembered for matching findings on a later run of the same drawing.

The web report shows a drawing preview, finding locations where available, severity/status counts, extracted title-block values, OCR text, dimension candidates, and image geometry candidates. PDF finding cards retain their one-based source page; selecting one switches the preview to that page and filters overlays to it. Findings without source coordinates remain explicitly unlocated. HTML/PDF reports identify each finding by its stable ID and include PDF page labels when available; the report image remains a first-page preview. The web PDF also includes recorded reviewer decisions, reviewer names, and notes. The desktop app provides a preview, finding table, status actions, HTML report export, approved-history insertion, and sign-off.

Sign-off requires an engineer name and a review decision for every finding (no findings left open). The web and desktop workflows also require confirmed image validation for raster sign-off. The React interface supports a named manual confirmation for an uncertain 2D image; the CAD-inspection workflow is separate and cannot use 2D sign-off. Final approval remains a human engineering responsibility.

The command-line interface writes HTML reports and optionally JSON for a single check. Batch runs write per-file HTML and JSON reports plus `summary.csv`.

## Web interface and API

The web interface has Verify, Runs, and Approved drawings pages. It supports uploads, category selection, optional history comparison, finding review, run deletion, approved DXF management, and sign-off. The default web command serves the built React frontend when `frontend/dist/index.html` exists; otherwise it falls back to the classic server-rendered interface. Use `--classic` to force the classic interface. FastAPI's interactive API documentation is available at `/docs`.

## Installation (Windows)

### Requirements

- Python 3.11 or 3.12 (the supplied Windows setup script recommends these versions).
- Node.js and npm only if you want to build or run the React frontend. The frontend package uses React 18, React Router 6, and Vite 5.
- Tesseract OCR for raster OCR and OCR of scanned PDF pages.
- ODA File Converter only for DWG input.

Clone the repository and run the supplied setup script:

```powershell
git clone https://github.com/skyUser-beep/drawing_checker_project.git
Set-Location drawing_checker_project
.\setup_windows.bat
```

The script creates `venv`, installs `requirements.txt`, and generates the sample DXF files. Alternatively, install the Python packages manually:

```powershell
py -3.12 -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

If Tesseract is not installed, install it and reopen PowerShell:

```powershell
winget install -e --id UB-Mannheim.TesseractOCR
```

If it is not on `PATH`, set `TESSERACT_CMD` to the full executable path (see Configuration). ODA File Converter must be installed separately for DWG conversion.

## Running the application

Run either supplied Windows launcher from the project root:

```powershell
.\run_gui.bat
.\run_web.bat
```

Or use the Python entry point directly:

```powershell
.\venv\Scripts\Activate.ps1
python -m drawing_checker gui
python -m drawing_checker web
```

The web application defaults to `http://127.0.0.1:8000`. Force the classic interface with:

```powershell
python -m drawing_checker web --classic
```

### Build the React frontend

From the project root:

```powershell
Set-Location frontend
npm install
npm run build
Set-Location ..
```

The build output is `frontend/dist/`. With that build present, `python -m drawing_checker web` serves the React application and API together.

For frontend development, run the backend from the project root in one terminal:

```powershell
.\venv\Scripts\Activate.ps1
python -m drawing_checker web
```

In a second terminal:

```powershell
Set-Location frontend
npm install
npm run dev
```

Open `http://localhost:5173`. Vite proxies `/api` requests to the backend on port 8000.

### CLI examples

Create sample drawings:

```powershell
python -m drawing_checker make-sample
```

Check one DXF and write HTML and JSON:

```powershell
python -m drawing_checker check samples\bad.dxf --category bracket --out report.html --json report.json
```

Check a raster image:

```powershell
python -m drawing_checker check C:\drawings\scan.png --category plate --out image_report.html --json image_report.json
```

Compare against approved references by supplying the database:

```powershell
python -m drawing_checker check C:\drawings\new_part.dxf --category bracket --db data\history.db
```

Process a folder:

```powershell
python -m drawing_checker batch C:\drawings --category plate --out-dir reports --db data\history.db
```

Use `--image-kind cad_inspection` with a raster input to route it to the separate manual-review workflow.

## Configuration

`config/standards.yaml` is the default configuration. It defines allowed units, required title-block fields, note-detection expressions, matching and short-line tolerances, outline layers, maximum polyline vertices, per-category requirements, and history-comparison thresholds. Pass `--config C:\path\to\standards.yaml` to CLI commands that accept configuration, or set `DC_CONFIG`.

Relevant environment variables:

| Variable | Purpose |
|---|---|
| `DC_CONFIG` | Path to the standards YAML file when no `--config` argument is given. |
| `DC_DATA_DIR` | Web database, upload, and preview directory; defaults to `data`. |
| `DC_FRONTEND_DIST` | Alternate built frontend directory; defaults to `frontend/dist`. |
| `TESSERACT_CMD` | Full path to `tesseract.exe` when it is not found automatically. |
| `ODA_CONVERTER` | Full path to ODA File Converter for DWG conversion. |
| `DC_OCR_STRATEGY` | OCR mode: `ensemble` (default) or `fast`. |
| `DC_OCR_PASSES` | Comma-separated OCR pass definitions in `scale:binarize:psm` format. |
| `DC_OCR_REGIONS` | Extra OCR region pass: `auto` (default), `on`, or `off`. |
| `DC_IMAGE_CLASSIFIER` | Explicit path to a local image-classifier checkpoint. |
| `DC_SYMBOL_MODEL` | Explicit path to a local symbol-detector checkpoint. |

Example PowerShell settings:

```powershell
$env:TESSERACT_CMD = "C:\Program Files\Tesseract-OCR\tesseract.exe"
$env:ODA_CONVERTER = "C:\Program Files\ODA\ODAFileConverter\ODAFileConverter.exe"
$env:DC_CONFIG = "C:\drawing_checker_project\config\standards.yaml"
```

## Dependencies

Python dependencies are declared in `requirements.txt`: PySide6; FastAPI, Uvicorn, python-multipart, httpx, and Jinja2; PyMuPDF, pytesseract, Pillow, and OpenCV; ezdxf and PyYAML; PyTorch and torchvision; and pytest. Tesseract itself is a separate system executable. The React frontend dependencies are declared separately in `frontend/package.json` and installed with npm.

## Project structure

```text
drawing_checker_project/
├── benchmarks/
│   └── reference_drawings/       # Four labelled reference images and ground truth
├── config/
│   └── standards.yaml            # Rule and threshold settings
├── data/                         # Local databases, uploads, previews, and datasets
├── drawing_checker/
│   ├── ai/                       # OCR, image screening, geometry, model and benchmark tools
│   ├── api.py                    # React JSON API
│   ├── cli.py                    # CLI commands
│   ├── engine.py                 # Shared format routing and validation workflow
│   ├── extractor.py              # DXF extraction
│   ├── geometry.py               # CAD geometry checks
│   ├── history.py                # Approved-reference comparison
│   ├── pdf_input.py              # PDF and image extraction
│   ├── report.py / export.py     # HTML, JSON, and CSV output
│   ├── review.py                 # SQLite review storage
│   ├── gui.py                    # PySide6 desktop interface
│   └── webapp.py / ui.py         # Classic web interface
├── frontend/
│   ├── src/                      # React pages and components
│   ├── package.json
│   └── vite.config.js
├── samples/                      # Example DXF files
├── scripts/                      # Local dataset helper scripts
├── requirements.txt
├── pyproject.toml
├── Dockerfile
├── setup_windows.bat
├── setup_mac_linux.sh
├── run_gui.bat
├── run_web.bat
└── check_folder.bat
```

`data/`, `reports/`, and virtual-environment/build outputs are ignored by Git. The application creates its runtime databases and web upload/preview folders as needed.

## Limitations and follow-up work

- DXF is required for CAD geometry checks and approved-history comparison. PDF and raster inputs do not receive the DXF geometry rule set.
- Raster geometry is in pixels with no drawing-scale calibration. OCR, image screening, symbol detection, and dimension association can be wrong and require human verification.
- ISO 2768 linear tolerance comparisons are made only when drawing units are explicitly identified as millimetres. New history features retain units; legacy records without unit metadata remain stored but are excluded from comparisons that require a known unit system.
- The four-image benchmark is small and hand-labelled; it does not establish performance on other drawings.
- No trained image classifier or symbol-detector weights are included. Training requires representative local data and independent evaluation.
- PDF page navigation and page-local text/annotation highlighting are supported where extraction established a source location. Raster PDF geometry remains an uncalibrated candidate and exact geometry highlighting is unavailable when no trustworthy source location exists. No provenance-backed real engineering PDF samples with known ground truth are bundled; current multi-page PDF tests are synthetic technical fixtures and do not establish OCR or engineering-detection accuracy.
- The repository includes pytest tests under `tests/`; run them with `pytest -q`.
- The Dockerfile references `requirements-full.txt`, which is absent from the project tree; the container build is therefore not verified.

Possible future work (not currently implemented) includes expanding and independently validating the labelled benchmark, wiring image-text overlap detection into the image workflow, adding PDF geometry extraction, and aligning the Docker build with the available dependency files.

## License

No license file was present in the inspected project tree. Check with the project owner before redistributing the code.
