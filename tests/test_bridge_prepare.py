"""No network, model or ClawArena installation is needed for configuration checks."""

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from bridge.prepare import MAPPING, prepare


class ConfigTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.base = self.root / "tests.json"
        self.output = self.root / "tests.docket.json"
        self.manifest = self.root / MAPPING["manifest"]
        self.manifest.parent.mkdir()
        self.manifest.write_bytes(b"{}\n")
        self.base.write_text(
            json.dumps(
                {
                    "frameworks": {"existing": {"manifest": "other/manifest.json"}},
                    "tests": [{"id": "oak", "desc": "树木"}],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

    def test_only_mapping_is_added_and_repeats_are_idempotent(self):
        original = self.base.read_bytes()
        receipt = prepare(self.base)
        self.assertEqual(receipt, prepare(self.base))
        self.assertEqual(self.base.read_bytes(), original)
        self.assertEqual(self.manifest.read_bytes(), b"{}\n")
        new = json.loads(self.output.read_bytes())
        self.assertEqual(new["frameworks"].pop("docket"), MAPPING)
        self.assertEqual(new, json.loads(original))
        self.assertEqual(
            set(receipt), {"tests.json", "tests.docket.json", MAPPING["manifest"]}
        )
        for name, digest in receipt.items():
            self.assertEqual(
                digest, hashlib.sha256((self.root / name).read_bytes()).hexdigest()
            )

    def test_no_overwrite(self):
        self.output.write_bytes(b"keep this content")
        with self.assertRaises(FileExistsError):
            prepare(self.base)
        self.assertEqual(self.output.read_bytes(), b"keep this content")

    def test_reject_duplicate_keys_and_existing_frameworks(self):
        for doc in [
            b'{"frameworks":{},"frameworks":{}}',
            b'{"frameworks":{"docket":null}}',
            b'{"frameworks":[]}',
            b'{"frameworks":{},"field":NaN}',
        ]:
            with self.subTest(doc=doc):
                self.base.write_bytes(doc)
                with self.assertRaises(ValueError):
                    prepare(self.base)
                self.assertFalse(self.output.exists())

    def test_missing_manifest(self):
        self.manifest.rename(self.root / "saved.json")
        with self.assertRaises(FileNotFoundError):
            prepare(self.base)
        self.assertFalse(self.output.exists())
