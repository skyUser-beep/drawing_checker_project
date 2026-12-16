
# Drawing Checker
### AI-Assisted Mechanical Drawing Verification

Drawing Checker is a Python-based application that helps engineers identify missing information, inconsistent dimensions, manufacturing omissions, and deviations in mechanical engineering drawings before release.

It supports CAD drawings, PDFs, and raster images through rule-based validation, OCR, computer vision, and optional locally trained AI models.

**Important:** Drawing Checker provides verification assistance. Every finding must be reviewed by a responsible engineer before final approval.

---

## Features

| Module | Features |
|---|---|
| CAD Processing | DXF extraction and DWG conversion |
| PDF Processing | Text extraction, previews, and OCR |
| Image Processing | JPG, JPEG, PNG, TIFF, and BMP |
| OCR | Text recognition, dimension parsing, confidence scores |
| Geometry Detection | Lines, circles, contours, and repeated features |
| Drawing Validation | Title blocks, units, tolerances, and annotations |
| History Comparison | Compare drawings against approved references |
| Review System | Accept, Reject, Corrected, and Not Applicable |
| AI Classification | Engineering and non-engineering image screening |
| Desktop Application | PySide6 interface |
| Web Application | FastAPI backend with React frontend |
| CLI | Individual drawing and batch-folder processing |
| Reports | HTML, JSON, and CSV exports |

## Supported Drawing Categories

- Bracket
- Plate
- Shaft
- Gear
- Frame
- General

Categories and validation thresholds can be configured through `config/standards.yaml`.

---

## Technology Stack

| Technology | Purpose |
|---|---|
| Python | Core application |
| PySide6 | Desktop interface |
| FastAPI | Backend and REST API |
| React | Web frontend |
| Vite | Frontend development and build |
| ezdxf | DXF extraction |
| PyMuPDF | PDF processing |
| Tesseract OCR | Text recognition |
| OpenCV | Image processing and geometry detection |
| PyTorch | Optional AI classification and detection |
| SQLite | Review and drawing history |
| Pytest | Automated testing |

---

## Project Structure

```text
drawing_checker_project/
│
├── drawing_checker/
│   ├── ai/
│   ├── __init__.py
│   ├── __main__.py
│   ├── cli.py
│   ├── engine.py
│   ├── extractor.py
│   ├── pdf_input.py
│   ├── image_input.py
│   ├── models.py
│   ├── rules.py
│   ├── geometry.py
│   ├── history.py
│   ├── review.py
│   ├── report.py
│   ├── export.py
│   ├── gui.py
│   └── webapp.py
│
├── frontend/
│   ├── src/
│   ├── package.json
│   └── vite.config.js
│
├── config/
│   └── standards.yaml
│
├── tests/
│
├── samples/
│
├── benchmarks/
│
├── scripts/
│
├── models/
├── data/
├── reports/
│
├── docs/
├── requirements.txt
├── pyproject.toml
├── Dockerfile
├── README.md
├── .gitignore
├── setup_windows.bat
├── setup_mac_linux.sh
├── run_gui.bat
├── run_web.bat
└── check_folder.bat
```

---

## Installation

### Requirements

- Python 3.11 or 3.12
- Git
- Node.js 18 or newer (React frontend)
- Tesseract OCR (for image and scanned PDF text recognition)
- ODA File Converter (optional, for DWG conversion)

### Windows Setup

Clone the repository:

```powershell
git clone https://github.com/skyUser-beep/drawing_checker_project.git

cd drawing_checker_project
```

Run the setup script:

```powershell
setup_windows.bat
```

Alternatively, install manually:

```powershell
python -m venv venv

venv\Scripts\activate

python -m pip install --upgrade pip

pip install -r requirements.txt
```

### Linux / macOS Setup

```bash
git clone https://github.com/skyUser-beep/drawing_checker_project.git

cd drawing_checker_project

chmod +x setup_mac_linux.sh

./setup_mac_linux.sh
```

---

## Running the Application

### Desktop Application

Windows:

```powershell
run_gui.bat
```

Or:

```powershell
python -m drawing_checker gui
```

### Web Application

Windows:

```powershell
run_web.bat
```

Or:

```powershell
python -m drawing_checker web
```

Open:

```text
http://127.0.0.1:8000
```

### Classic Web Interface

```powershell
python -m drawing_checker web --classic
```

---

## React Frontend

The web application uses React 18, Vite, React Router, and FastAPI.

### Production Build

First start from the project root:

```powershell
cd frontend

npm install

npm run build
```

The build creates:

```text
frontend/dist/
```

FastAPI serves the React application when the production build exists.

### Development Mode

Use two terminals.

Terminal 1 — Backend:

```powershell
python -m drawing_checker web
```

Terminal 2 — Frontend:

```powershell
cd frontend

npm install

npm run dev
```

Development frontend:

```text
http://localhost:5173
```

The Vite development server proxies API requests to the FastAPI backend.

---

## Command Line Interface

### Generate Sample Drawings

```powershell
python -m drawing_checker make-sample
```

### Check a DXF Drawing

```powershell
python -m drawing_checker check samples\bad.dxf --category bracket --out report.html --json report.json
```

### Check an Image

```powershell
python -m drawing_checker check test_scan.jpg --category default --out image_report.html --json image_report.json
```

### Add Approved Drawings to History

```powershell
python -m drawing_checker add-folder samples --category bracket --db data\history.db
```

Use a folder containing only drawings that have actually been approved for the relevant category.

### Compare a New Drawing

```powershell
python -m drawing_checker check new.dxf --category bracket --db data\history.db
```

### Batch Processing

```powershell
python -m drawing_checker batch C:\drawings --category plate --out-dir reports --db data\history.db
```

Batch processing checks supported drawings in a folder and generates reports and a CSV summary.

---

## DWG File Support

DWG processing requires the external ODA File Converter.

1. Install ODA File Converter.
2. Ensure it is accessible to the application.
3. If necessary, configure the `ODA_CONVERTER` environment variable with its executable path.

Alternatively, convert DWG files to DXF using AutoCAD:

```text
SAVEAS → AutoCAD 2018 DXF
```

---

## Drawing Validation Rules

Drawing Checker identifies common drawing omissions and inconsistencies.

| Code | Description |
|---|---|
| R001 | Title block field missing |
| R002 | Units missing |
| R003 | Tolerance incomplete |
| R004 | Surface finish missing |
| R005 | Heat treatment missing |
| R006 | Dimensions missing |
| R007 | Thread depth missing |
| R008 | GD&T missing |
| R009 | Counterbore depth |
| R010 | Countersink angle |
| G001 | Hole without diameter specification |
| G002 | Dimension text overridden |
| G003 | Duplicate dimension |
| G004 | Hole too close to edge |
| G005 | Hole symmetry hint |
| H001 | Hole diameter differs from approved references |
| H002 | Material differs from approved references |
| X001 | Input limitation or extraction warning |

---

## OCR and Image Processing

Raster drawing processing uses local image-analysis tools.

The pipeline includes:

- Image preprocessing.
- Multiple OCR passes.
- Text and dimension extraction.
- Dimension parsing.
- OCR confidence evaluation.
- Pixel-based geometry detection.
- Image validation and manual-review recommendations.

### OCR Configuration

The OCR engine supports configurable processing strategies.

Fast mode:

```powershell
$env:DC_OCR_STRATEGY="fast"
```

Custom OCR passes:

```powershell
$env:DC_OCR_PASSES="1:none:11,1:otsu:12"
```

Image-region processing:

```powershell
$env:DC_OCR_REGIONS="auto"
```

Available region modes:

- `on`
- `off`
- `auto`

The default automatic mode enables the blob-level number pass for smaller images.

### Image Processing Limitations

- OCR results are candidates, not guaranteed engineering measurements.
- Pixel-based geometry has no calibrated physical scale.
- Low-confidence text requires manual verification.
- Image screening can recommend manual review when evidence is insufficient.

---

## Benchmark and OCR Evaluation

The benchmark module measures OCR and drawing-extraction performance against reference drawings.

Run the benchmark:

```powershell
python -m drawing_checker.ai.benchmark benchmarks/reference_drawings
```

Export benchmark results:

```powershell
python -m drawing_checker.ai.benchmark benchmarks/reference_drawings --json out.json --min-text-recall 0.6
```

### Reference Benchmark Results

| Metric | Before | After |
|---|---:|---:|
| OCR text recall | 25% | 78% |
| Images confirmed as drawings | 1 of 4 | 3 of 4 |
| Title-block checks | 0 of 3 | 10 of 11 |
| Rule expectations | 0 of 2 | 7 of 7 |
| Dimension recall | 0% | 42% |

These results were measured using four reference images.

The dataset is small and hand-selected. Results should be treated as regression benchmarks, not as a guarantee of accuracy on other drawings.

Add more representative reference drawings and ground-truth annotations before relying on these metrics.

---

## AI Image Classification

Drawing Checker supports an optional local PyTorch image classifier.

It screens images into three outcomes:

| Result | Behaviour |
|---|---|
| Likely engineering drawing | Drawing analysis may continue |
| Not an engineering drawing | Drawing checks are stopped |
| Uncertain | Manual review is recommended |

Classification thresholds:

- Confidence of 0.90 or higher: likely engineering drawing.
- Confidence of 0.10 or lower: not an engineering drawing.
- Between these thresholds: uncertain.

These are screening thresholds, not calibrated accuracy guarantees.

### Dataset Preparation

Initialize a classification dataset:

```powershell
python -m drawing_checker.ai.image_classification_dataset init C:\drawing_dataset
```

Recommended structure:

```text
drawing_dataset/
│
├── engineering/
│   ├── bracket/
│   ├── plate/
│   ├── shaft/
│   ├── gear/
│   ├── frame/
│   ├── scanned/
│   └── other/
│
├── not_engineering/
│   ├── photographs/
│   ├── screenshots/
│   ├── documents/
│   ├── text_only/
│   ├── geometric_diagrams/
│   └── other/
│
└── groups.csv
```

Add representative images to both classes.

### Dataset Validation

Generate a dataset summary:

```powershell
python -m drawing_checker.ai.image_classification_dataset summary C:\drawing_dataset
```

Validate:

```powershell
python -m drawing_checker.ai.image_classification_dataset validate C:\drawing_dataset
```

Create group-aware splits:

```powershell
python -m drawing_checker.ai.image_classification_dataset split C:\drawing_dataset --output C:\drawing_dataset\splits
```

Each class needs at least three independent source groups to populate training, validation, and test splits. This is only a structural minimum, not sufficient evidence of model quality.

Related pages, crops, and scans from the same original drawing must share one group ID to prevent data leakage.

### Train the Classifier

After preparing and validating a sufficiently large dataset:

```powershell
python -m drawing_checker.ai.train_image_classifier --dataset C:\drawing_dataset --splits C:\drawing_dataset\splits\splits.json --epochs 20 --batch-size 8
```

Versioned checkpoints and evaluation metrics are saved under:

```text
data/image_classifier/
```

The `latest.json` file selects the checkpoint used by the application.

To select a specific checkpoint:

```powershell
$env:DC_IMAGE_CLASSIFIER="C:\path\to\checkpoint.pt"
```

The classifier is optional. Without a trained checkpoint, the application uses its existing heuristic screening process.

**No trained engineering classifier is included with this repository.**

---

## Optional Symbol Detection Training

The project also includes an optional local object-detection pipeline using PyTorch and torchvision Faster R-CNN with a MobileNetV3 backbone.

It supports annotated drawing symbols and geometry-related objects.

Initialize a dataset:

```powershell
python -m drawing_checker.ai.dataset C:\drawing_dataset --init
```

Add images under `images/` and YOLO-format annotations under `labels/`.

Validate and split:

```powershell
python -m drawing_checker.ai.dataset C:\drawing_dataset --output C:\drawing_dataset\splits
```

Train:

```powershell
python -m drawing_checker.ai.train --dataset C:\drawing_dataset --splits C:\drawing_dataset\splits\splits.json --epochs 10 --batch-size 1
```

Evaluate:

```powershell
python -m drawing_checker.ai.evaluate --dataset C:\drawing_dataset --splits C:\drawing_dataset\splits\splits.json --checkpoint models\symbol_detector\checkpoint.pt --split test
```

For inference, configure:

```powershell
$env:DC_SYMBOL_MODEL="C:\path\to\checkpoint.pt"
```

Training requires properly annotated and representative engineering drawings. Model performance must be evaluated on independent held-out data.

---

## REST API

The FastAPI backend exposes endpoints for drawing processing, run management, review decisions, and approved drawing history.

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/api/meta` | Categories and accepted file types |
| POST | `/api/check` | Upload and check a drawing |
| GET | `/api/runs` | List processing runs |
| GET | `/api/runs/{id}` | Retrieve run details |
| PATCH | `/api/runs/{id}/findings/{index}` | Update finding status |
| POST | `/api/runs/{id}/signoff` | Sign off a drawing |
| DELETE | `/api/runs/{id}` | Delete a run |
| GET/POST | `/api/history` | View and add approved drawings |
| DELETE | `/api/history/{id}` | Remove a history entry |

The sign-off workflow blocks approval when required image confirmation is missing or open errors remain.

---

## Testing

The project uses Pytest for automated testing.

Run the complete test suite:

```powershell
pytest -q
```

Or:

```powershell
python -m pytest
```

Tests cover:

- CAD extraction and validation.
- Rule-based checking.
- Image processing and OCR.
- AI classification.
- API and web workflows.
- Review and history management.
- Desktop application functionality.

---

## External Dependencies

### Tesseract OCR

Install on Windows:

```powershell
winget install -e --id UB-Mannheim.TesseractOCR
```

Restart the terminal after installation.

If Tesseract is installed in a custom location, configure `TESSERACT_CMD` with its executable path.

### ODA File Converter

Required only for DWG conversion. Install separately from the official ODA website.

### Node.js

Node.js 18 or newer is required to build and run the React frontend.

---

## License

See the repository license information for applicable usage and distribution terms.
