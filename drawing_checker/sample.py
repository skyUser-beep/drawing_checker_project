"""Generate example DXF drawings for demos and regression tests."""
import ezdxf


def make_sample(path, good=False, hole=12.0, drawing_no="BRK-NEW"):
    """Write a demo bracket DXF with selected properties."""
    doc = ezdxf.new("R2010", setup=True)
    doc.units = 4  # mm
    doc.layers.add("OUTLINE"); doc.layers.add("CENTER")
    msp = doc.modelspace()
    pts = [(0, 0), (100, 0), (100, 60), (0, 60), (0, 0)]
    msp.add_lwpolyline(pts, dxfattribs={"layer": "OUTLINE"})
    holes = [(25, 30), (75, 30)] if good else [(20, 30), (85, 30)]
    for c in holes:
        msp.add_circle(c, hole / 2, dxfattribs={"layer": "OUTLINE"})
    msp.add_linear_dim(base=(0, -15), p1=(0, 0), p2=(100, 0)).render()
    msp.add_linear_dim(base=(115, 0), p1=(100, 0), p2=(100, 60), angle=90).render()
    msp.add_diameter_dim(center=holes[0], radius=hole / 2, angle=45).render()
    if good:
        msp.add_diameter_dim(center=holes[1], radius=hole / 2, angle=135).render()
        msp.add_linear_dim(base=(0, -30), p1=holes[0], p2=holes[1]).render()
        msp.add_linear_dim(base=(0, 75), p1=(0, 0), p2=holes[0]).render()
        for x, hole_center in zip((-15, 130), holes):
            msp.add_linear_dim(base=(x, 0), p1=(0, 0), p2=hole_center, angle=90).render()
        msp.add_text("DEBURR ALL SHARP EDGES", height=3, dxfattribs={"insert": (0, -97)})
    else:  # hole 2 has no dimension; the spacing dimension has a wrong text override
        msp.add_linear_dim(base=(0, -30), p1=holes[0], p2=holes[1], text="45").render()
    tb = [f"DRG NO: {drawing_no}", "REV: 02", "SCALE: 1:1", "UNITS: mm"]
    tb.append("MATERIAL: Mild Steel" if good else "MATERIAL:")
    for i, line in enumerate(tb):
        msp.add_text(line, height=3, dxfattribs={"insert": (0, -50 - i * 6)})
    if good:
        msp.add_text("GENERAL TOLERANCE ISO 2768-m", height=3, dxfattribs={"insert": (0, -85)})
        msp.add_text("SURFACE FINISH Ra 3.2", height=3, dxfattribs={"insert": (0, -91)})
    doc.saveas(path)
