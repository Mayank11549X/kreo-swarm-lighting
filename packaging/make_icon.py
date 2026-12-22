"""Draw the app icon (the same one the window uses) into an .ico file."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from PySide6.QtGui import QGuiApplication  # noqa: E402

app = QGuiApplication([])

from kreo_backlight.ui.icons import app_pixmap  # noqa: E402

target = Path(sys.argv[1] if len(sys.argv) > 1 else "app.ico")
if not app_pixmap(256).save(str(target), "ICO"):
    # Qt builds without the ICO writer: fall back to a PNG-in-ICO written by hand.
    import struct

    png_path = target.with_suffix(".png")
    app_pixmap(256).save(str(png_path), "PNG")
    data = png_path.read_bytes()
    header = struct.pack("<HHH", 0, 1, 1) + struct.pack("<BBBBHHII", 0, 0, 0, 0, 1, 32, len(data), 22)
    target.write_bytes(header + data)
    png_path.unlink()
print(f"Wrote {target}")
