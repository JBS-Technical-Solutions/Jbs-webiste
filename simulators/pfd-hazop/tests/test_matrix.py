"""Risk is the uploaded matrix cell for that row's C and L."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

import pymupdf

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from hazop.matrix import load_risk_matrix, lookup_risk, read_matrix_image  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "samples" / "risk_matrix.jpg"
PHOTO = Path(r"C:\Users\krish\JBS Tech\Website\P&ID to Knowledge Graph\final hazop\Hazop\Risk Matrix.png")

# Columns of the uploaded sheet run from C=6 to C=1. Rows run from L=1 to L=6.
EXPECTED = {
    1: [6, 5, 4, 3, 2, 1],
    2: [7, 6, 5, 4, 3, 2],
    3: [8, 7, 6, 5, 4, 3],
    4: [9, 8, 7, 6, 5, 4],
    5: [10, 9, 8, 7, 6, 5],
    6: [10, 10, 9, 8, 7, 6],
}


def _assert_sheet(test: unittest.TestCase, data: dict) -> None:
    test.assertEqual(data.get("read_from"), "image")
    for likelihood, row in EXPECTED.items():
        got = [lookup_risk(data, consequence, likelihood) for consequence in range(6, 0, -1)]
        test.assertEqual(got, row, f"L={likelihood}")
    test.assertEqual(lookup_risk(data, 3, 4), 6)
    test.assertEqual(lookup_risk(data, 4, 1), 4)
    test.assertEqual(lookup_risk(data, 6, 6), 10)


class RiskMatrixPicture(unittest.TestCase):
    def test_sample_jpg(self):
        _assert_sheet(self, read_matrix_image(SAMPLE))

    def test_uploaded_photo(self):
        if not PHOTO.exists():
            self.skipTest("uploaded risk matrix photo is not on this machine")
        _assert_sheet(self, load_risk_matrix(PHOTO))

    def test_pdf_page(self):
        with tempfile.TemporaryDirectory() as folder:
            pdf = Path(folder) / "matrix.pdf"
            image = pymupdf.open(SAMPLE)
            doc = pymupdf.open()
            page = doc.new_page(width=image[0].rect.width, height=image[0].rect.height)
            page.insert_image(page.rect, filename=str(SAMPLE))
            doc.save(pdf)
            doc.close()
            image.close()
            _assert_sheet(self, read_matrix_image(pdf))


if __name__ == "__main__":
    unittest.main()
