"""Export checker results as JSON and batch summaries as CSV."""
import csv, json


def to_json(path, data, findings, category):
    """Write normalized drawing data, AI candidates, and findings to JSON."""
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"file": data.path, "category": category, "units": data.units,
                   "title_block": data.title_block,
                   "dimensions": [d.to_dict() for d in data.dimension_predictions],
                   "datum_references": [
                       reference.to_dict() for reference in data.datum_references
                   ],
                   "dimension_associations": data.dimension_associations,
                   "image_geometry": data.image_geometry,
                   "symbol_predictions": data.symbol_predictions,
                   "text_regions": [
                       {
                           "text": text.text,
                           "location": text.pos,
                           "confidence": text.confidence,
                           "bbox": text.bbox,
                       }
                       for text in data.texts
                   ],
                   "findings": [f.to_dict() for f in findings]},
                  fh, indent=2, ensure_ascii=False)


def to_csv(path, rows):
    """Write batch summary dictionaries to a spreadsheet-friendly CSV file."""
    if not rows:
        return
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader(); w.writerows(rows)
