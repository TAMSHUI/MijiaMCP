import logging
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from utils.auth_manager import AuthDataManager
from utils.logger import reset_logging, setup_logging
from utils.paths import cache_directory, data_directory, log_directory


class DeploymentPathTests(unittest.TestCase):
    def test_legacy_defaults(self):
        with patch.dict(os.environ, {}, clear=True):
            root = Path.home() / ".miot-mcp"
            self.assertEqual(data_directory(), root)
            self.assertEqual(log_directory(), root)
            self.assertEqual(cache_directory(), root)
            self.assertEqual(AuthDataManager().get_file_path(), root / "auth_data.json")

    def test_directories_and_explicit_constructor(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with patch.dict(os.environ, {
                "MIJIA_DATA_DIR": str(root / "data"),
                "MIJIA_LOG_DIR": str(root / "nested" / "logs"),
                "MIJIA_CACHE_DIR": str(root / "cache"),
            }):
                self.assertEqual(AuthDataManager().get_file_path(), root / "data" / "auth_data.json")
                self.assertEqual(AuthDataManager(root / "other").get_file_path(), root / "other" / "auth_data.json")
                self.assertEqual(cache_directory(), root / "cache")
                reset_logging()
                try:
                    self.assertEqual(setup_logging(), root / "nested" / "logs" / "run.log")
                finally:
                    for handler in logging.getLogger().handlers:
                        handler.close()
                    reset_logging()

    def test_invalid_directories(self):
        for value in ("", "relative", "/", "/tmp/.."):
            with self.subTest(value=value), patch.dict(os.environ, {"MIJIA_DATA_DIR": value}):
                with self.assertRaises(ValueError):
                    data_directory()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            link = root / "link"
            link.symlink_to(root, target_is_directory=True)
            with patch.dict(os.environ, {"MIJIA_CACHE_DIR": str(link)}):
                with self.assertRaises(ValueError):
                    cache_directory()

    def test_cache_override_reaches_library_device_constructor(self):
        import adapter.mijia_adapter as adapter
        import mijiaAPI.devices as devices

        with tempfile.TemporaryDirectory() as temporary:
            with patch.dict(os.environ, {"MIJIA_CACHE_DIR": temporary}):
                with patch.object(adapter, "_get_device_info", return_value={}) as lookup:
                    devices.get_device_info("spec-type", cache_path="/legacy/auth")
                    lookup.assert_called_once_with("spec-type", cache_path=Path(temporary))
            with patch.dict(os.environ, {}, clear=True):
                with patch.object(adapter, "_get_device_info", return_value={}) as lookup:
                    devices.get_device_info("spec-type", cache_path="/legacy/auth")
                    lookup.assert_called_once_with("spec-type", cache_path="/legacy/auth")


if __name__ == "__main__":
    unittest.main()
