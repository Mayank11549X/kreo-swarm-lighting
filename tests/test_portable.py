import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests import SRC  # noqa: F401

from kreo_backlight import settings


class PortableTests(unittest.TestCase):
    def setUp(self):
        settings._DATA_DIR = None

    def tearDown(self):
        settings._DATA_DIR = None

    def test_packaged_app_keeps_data_next_to_the_exe(self):
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder) / "Kreo Swarm Lighting.exe"
            with mock.patch.object(sys, "frozen", True, create=True), \
                    mock.patch.object(sys, "executable", str(exe)), \
                    mock.patch.dict(os.environ, {"KREO_LIGHTING_DATA": ""}):
                self.assertEqual(settings.data_dir(), exe.resolve().parent / "data")
                self.assertTrue(settings.is_portable())

    def test_read_only_folder_falls_back_to_appdata(self):
        with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryDirectory() as appdata:
            exe = Path(folder) / "app.exe"
            real = settings._writable
            with mock.patch.object(sys, "frozen", True, create=True), \
                    mock.patch.object(sys, "executable", str(exe)), \
                    mock.patch.dict(os.environ, {"KREO_LIGHTING_DATA": "", "APPDATA": appdata}), \
                    mock.patch.object(settings, "_writable", lambda p: p.name != "data" and real(p)):
                self.assertEqual(settings.data_dir(), Path(appdata) / "Kreo Swarm Lighting")
                self.assertFalse(settings.is_portable())

    def test_override(self):
        with tempfile.TemporaryDirectory() as folder:
            with mock.patch.dict(os.environ, {"KREO_LIGHTING_DATA": folder}):
                self.assertEqual(settings.data_dir(), Path(folder))


if __name__ == "__main__":
    unittest.main()
