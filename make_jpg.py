"""Create a sample raster drawing for manual OCR checks."""
from PIL import Image, ImageDraw, ImageFont

# Draw a clean, high-contrast sample so OCR setup can be checked independently
# of a real engineering drawing or external image dataset.
img = Image.new("RGB", (1600, 1000), "white")
d = ImageDraw.Draw(img)
f = ImageFont.load_default(size=38)
d.rectangle([80, 80, 1500, 500], outline="black", width=4)
lines = ["MATERIAL: Mild Steel", "DRG NO: SCN-77", "REV: 03", "SCALE: 1:1", "UNITS: mm",
         "GENERAL TOLERANCE ISO 2768-m", "SURFACE FINISH Ra 3.2", "M8 THREAD"]
for i, t in enumerate(lines):
    d.text((100, 560 + i * 60), t, fill="black", font=f)
img.save("test_scan.jpg")
print("test_scan.jpg created")
