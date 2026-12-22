"""Write a Windows version resource for the exe (shown in Properties > Details)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from kreo_backlight import __version__  # noqa: E402

parts = [int(p) for p in __version__.split(".")[:3]] + [0]
numbers = ", ".join(str(p) for p in (parts + [0, 0, 0])[:4])
text = f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers=({numbers}), prodvers=({numbers}), mask=0x3f, flags=0x0, OS=0x40004,
                    fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('FileDescription', 'Kreo Swarm Lighting'),
      StringStruct('ProductName', 'Kreo Swarm Lighting'),
      StringStruct('FileVersion', '{__version__}'),
      StringStruct('ProductVersion', '{__version__}'),
      StringStruct('OriginalFilename', 'Kreo Swarm Lighting.exe'),
      StringStruct('LegalCopyright', 'MIT License'),
    ])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""
target = Path(sys.argv[1] if len(sys.argv) > 1 else "version_info.txt")
target.write_text(text, encoding="utf-8")
print(f"Wrote {target}")
