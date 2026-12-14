import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from vision_runs import digest
from vision_runs.storage import output_root, verify_manifest


class Storage(unittest.TestCase):
    def test_configurable_root(self):
        with patch.dict("os.environ", {"VISION_OUTPUT_ROOT": "custom"}):
            self.assertEqual(output_root(), Path("custom").resolve())
            self.assertEqual(output_root("override"), Path("override").resolve())

    def test_integrity(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "a sample"
            data.write_bytes(b"content")
            manifest = root / "SHA256SUMS"
            line = f"{digest(data)}  a sample\n"
            manifest.write_text(line)
            self.assertEqual(verify_manifest(manifest), 1)
            for invalid in [
                "",
                line * 2,
                line.replace("a sample", "../other"),
                line.replace("a sample", str(data)),
            ]:
                manifest.write_text(invalid)
                with self.assertRaises(ValueError):
                    verify_manifest(manifest)
            manifest.write_text(line)
            data.write_bytes(b"corrupted")
            with self.assertRaisesRegex(ValueError, "hash mismatch"):
                verify_manifest(manifest)
