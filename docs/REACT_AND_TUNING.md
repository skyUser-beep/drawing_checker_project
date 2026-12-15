# React frontend, OCR tuning and benchmark

Everything here is additive: no existing module was rewritten. Run `python -m pytest` after copying.

## 1. React frontend (Vite + React 18 + React Router) on the FastAPI backend

    python -m drawing_checker web            # one port; serves React if frontend/dist exists, else the classic pages
    python -m drawing_checker web --classic  # force the original server-rendered pages

Build once (needs Node 18+; `winget install OpenJS.NodeJS.LTS` on Windows):

    cd frontend
    npm install
    npm run build        # writes frontend/dist, which FastAPI serves

Development with hot reload (two terminals):

    python -m drawing_checker web            # API on :8000
    cd frontend && npm run dev               # UI on http://localhost:5173, /api is proxied to :8000

`drawing_checker/api.py` is a JSON API over the same engine, review store and history database:

    GET    /api/meta                           categories, accepted file types
    POST   /api/check            (multipart)   file, category, use_history  -> {id}
    GET    /api/runs                           list with open-finding counters
    GET    /api/runs/{id}                      findings, preview (svg | image), image overlay, title block, validation
    PATCH  /api/runs/{id}/findings/{index}     {status, note}
    POST   /api/runs/{id}/signoff              {engineer}  (409 if an image is not confirmed; 400 if errors are open)
    DELETE /api/runs/{id}
    GET/POST /api/history ,  DELETE /api/history/{id}

The image-validation gate is respected: unconfirmed images show only the screening result, no OCR
candidates, and sign-off is blocked.

## 2. OCR tuning on the reference drawings

`drawing_checker/ai/ocr_engine.py` now runs several complementary OCR passes (native scale sparse text,
Otsu, 3x adaptive) and merges the words, then rebuilds lines from word geometry. The old single pass upscaled
every image to 2000 px, which dropped text recall on one reference image from 100% to 0%.

Switches: `DC_OCR_STRATEGY=fast` restores the original single pass; `DC_OCR_PASSES="1:none:11,1:otsu:12"`
overrides the passes; `DC_OCR_REGIONS=on|off|auto` controls the blob-level number pass (auto = images <= 500 px).

Other changes: diameter-symbol misreads (`@.406`, `05.90` -> `Ø`) are repaired; title-block parsing accepts
`MATERIAL - AISI 1020`, trims neighbouring cells and normalises `1 : 2`; a plain word such as "table" is not a
revision; callouts are read as multi-line blocks; external threads (`UNF-2A`) no longer need a depth; new rules
R009 (counterbore depth) and R010 (countersink angle); the image validator recognises more drawing vocabulary
(`Ø.406`, `UNC/UNF`, `CBORE/CSK`, `TOLERANCES`, `1.750±.005`) but not generic words such as "thread".

## 3. Benchmark (the measurable form of "training on these images")

    python -m drawing_checker.ai.benchmark benchmarks/reference_drawings
    python -m drawing_checker.ai.benchmark benchmarks/reference_drawings --json out.json --min-text-recall 0.6

`benchmarks/reference_drawings/ground_truth.json` is hand-labelled from what is printed on the four images.
Add your own drawings and entries, and re-run after every OCR/parser/rule change.

Measured on the four reference images (no trained classifier present, heuristic gate):

| metric                                  | before | after |
|-----------------------------------------|--------|-------|
| OCR text recall                         | 25%    | 78%   |
| images confirmed as drawings            | 1 of 4 | 3 of 4|
| title-block checks (confirmed images)   | 0 of 3 | 10 of 11 |
| rule expectations (confirmed images)    | 0 of 2 | 7 of 7 |
| dimension recall (confirmed images)     | 0%     | 42%   |

Pipeline metrics before/after cover different numbers of confirmed images, so only the OCR recall and the
confirmed count are strictly comparable. Four images is a tiny, hand-picked set: treat these as regression
floors, not as accuracy on your own drawings.

## 4. Classifier training: what these four images can and cannot do

The repository's image classifier needs two classes. These four images are `engineering` examples only, and four
drawings cannot give a reliable model. `scripts/seed_classifier_dataset.py` lays them out in the dataset format:

    python scripts/seed_classifier_dataset.py --dataset C:\drawing_dataset

Then add real `not_engineering` images (photos, screenshots, documents, charts) with a group id per independent
source, and follow the README steps (validate, split, train). The training pipeline was smoke-tested end to end
here with the four images plus throw-away synthetic negatives (validate, split, train, checkpoint): it runs, but
the resulting metrics are meaningless and no checkpoint is shipped.
