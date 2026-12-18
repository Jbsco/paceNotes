"""The list of included library items in docs/library.md."""
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import library_doc  # noqa: E402


class LibraryDoc(unittest.TestCase):
    def test_every_item_and_regimen_is_listed(self):
        with open(os.path.join(ROOT, "library.json"), encoding="utf-8") as fh:
            lib = json.load(fh)
        text = library_doc.render(lib)
        for item in lib["items"]:
            self.assertIn("**%s**" % item["title"], text)
            self.assertIn("`%s`" % item["id"], text)
        for regimen in lib["regimens"]:
            self.assertIn("### " + regimen["title"], text)
        self.assertEqual(text.count("\n## "), len({item["path"][0] for item in lib["items"]}) + 2, "contents, each category, regimens")

    def test_file_matches_library(self):
        self.assertEqual(library_doc.main(["--check"]), 0, "run tools/library_doc.py after a change to library.json")


if __name__ == "__main__":
    unittest.main()
