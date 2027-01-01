import io
import zipfile

from django.test import SimpleTestCase
from pypdf import PdfWriter

from evidence.checks import MAX_BYTES, EvidenceRejected, validate


def blank_pdf():
    buf = io.BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=72, height=72)
    writer.write(buf)
    return buf.getvalue()


class ValidateTests(SimpleTestCase):
    def test_csv_is_detected_and_text_is_unchanged(self):
        text = "record_id,amount\nP-1,10.00\nP-2,20.50\n"
        result = validate(text.encode("utf-8"))
        self.assertEqual(result.detected, "csv")
        self.assertEqual(result.extracted_text, text)

    def test_plain_text_is_detected_and_text_is_unchanged(self):
        text = "Vendor approval memo.\nApproved by Helen.\n"
        result = validate(text.encode("utf-8"))
        self.assertEqual(result.detected, "txt")
        self.assertEqual(result.extracted_text, text)

    def test_ragged_csv_is_treated_as_text_not_csv(self):
        self.assertEqual(validate(b"a,b\n1,2,3\n").detected, "txt")

    def test_eml_is_detected_and_body_is_extracted(self):
        eml = "From: a@x.example\nTo: b@x.example\nSubject: Callback\n\nNo callback recorded.\n"
        result = validate(eml.encode("utf-8"))
        self.assertEqual(result.detected, "eml")
        self.assertIn("No callback recorded.", result.extracted_text)

    def test_pdf_is_detected(self):
        result = validate(blank_pdf())
        self.assertEqual(result.detected, "pdf")
        self.assertIsInstance(result.extracted_text, str)

    def test_png_and_jpg_are_detected_and_never_read(self):
        png = validate(b"\x89PNG\r\n\x1a\n" + b"\x00" * 64)
        jpg = validate(b"\xff\xd8\xff\xe0" + b"\x00" * 64)
        self.assertEqual((png.detected, png.extracted_text), ("png", ""))
        self.assertEqual((jpg.detected, jpg.extracted_text), ("jpg", ""))

    def test_real_xlsx_is_detected_and_not_read(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as archive:
            archive.writestr("[Content_Types].xml", "<Types/>")
            archive.writestr("xl/workbook.xml", "<workbook/>")
        result = validate(buf.getvalue())
        self.assertEqual((result.detected, result.extracted_text), ("xlsx", ""))

    def test_zip_that_is_not_xlsx_is_rejected(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as archive:
            archive.writestr("word/document.xml", "<doc/>")
        with self.assertRaises(EvidenceRejected) as ctx:
            validate(buf.getvalue())
        self.assertEqual(ctx.exception.code, "TYPE_NOT_ALLOWED")

    def test_renamed_executable_is_rejected(self):
        exe = b"MZ\x90\x00\x03\x00\x00\x00\x04\x00\x00\x00\xff\xff"
        with self.assertRaises(EvidenceRejected) as ctx:
            validate(exe)
        self.assertEqual(ctx.exception.code, "TYPE_NOT_ALLOWED")

    def test_oversize_file_is_rejected(self):
        with self.assertRaises(EvidenceRejected) as ctx:
            validate(b"a" * (MAX_BYTES + 1))
        self.assertEqual(ctx.exception.code, "FILE_TOO_LARGE")

    def test_empty_file_is_rejected(self):
        with self.assertRaises(EvidenceRejected) as ctx:
            validate(b"")
        self.assertEqual(ctx.exception.code, "EMPTY_FILE")
