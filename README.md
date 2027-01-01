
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

The application performs DXF-only dimension checks (D001–D006) to identify potentially missing overall dimensions, unannotated geometry, inconsistent dimension chains, quantity mismatches, and hole-centre dimension issues. G001 checks for circles without linked diameter or radius dimensions.

All findings are suggestions for engineer review and do not establish design intent.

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

The application uses local Tesseract OCR to extract drawing text, dimensions, confidence scores, and text locations.

Image screening uses OCR and pixel-based geometry analysis to identify potential engineering drawings. Optional locally trained AI models can classify images and detect symbols.

All OCR results, detected dimensions, and AI predictions are suggestions and must be verified by an engineer.

### OCR settings (PowerShell)

Set these in the same PowerShell session before launching the application:

```powershell
$env:DC_OCR_STRATEGY = "fast"  # ensemble is the default
$env:DC_OCR_PASSES = "1:none:11,1:otsu:12"
$env:DC_OCR_REGIONS = "auto"  # on, off, or auto
```

In `auto` mode, the extra text-region OCR pass is used for images whose smaller side is no more than 500 pixels.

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

