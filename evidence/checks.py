"""Evidence checks (KAN-69 v2.3).

- Size limit: 10 MB.
- The type is detected from the file's content. The file name and the
  browser's content type are never used to decide the type.
- Allowed types: PDF, TXT, EML, CSV, XLSX, PNG, JPG.
- Text is extracted only from PDF, TXT, EML and CSV, using Python libraries.
  PNG, JPG and XLSX are stored but never read. There is no OCR.
- Extracted text is returned unchanged.
"""
import csv
import email
import io
import re
import zipfile
from dataclasses import dataclass
from email import policy

from pypdf import PdfReader

MAX_BYTES = 10 * 1024 * 1024
EXTRACTABLE = frozenset({"pdf", "txt", "eml", "csv"})
ACCEPTED_EXTENSIONS = {
    "pdf": {"pdf"},
    "txt": {"txt"},
    "csv": {"csv", "txt"},
    "eml": {"eml"},
    "png": {"png"},
    "jpg": {"jpg", "jpeg"},
    "xlsx": {"xlsx"},
}
_EML_HEADER = re.compile(r"^(From|To|Subject|Date|Message-ID):", re.IGNORECASE | re.MULTILINE)
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


class EvidenceRejected(Exception):
    def __init__(self, code, message):
        super().__init__(code)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class CheckResult:
    detected: str
    extracted_text: str


def validate(data: bytes) -> CheckResult:
    if not data:
        raise EvidenceRejected("EMPTY_FILE", "The file is empty.")
    if len(data) > MAX_BYTES:
        raise EvidenceRejected("FILE_TOO_LARGE", "This file is larger than 10 MB.")
    kind = _detect(data)
    if kind is None:
        raise EvidenceRejected(
            "TYPE_NOT_ALLOWED",
            "This file type is not allowed. Upload PDF, TXT, EML, CSV, XLSX, PNG or JPG.",
        )
    return CheckResult(detected=kind, extracted_text=_extract(kind, data))


def _detect(data: bytes):
    if data.startswith(b"%PDF-"):
        return "pdf"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data.startswith(b"PK\x03\x04"):
        return "xlsx" if _is_xlsx(data) else None
    text = _decode_text(data)
    if text is None:
        return None
    if _is_eml(text):
        return "eml"
    if _is_csv(text):
        return "csv"
    return "txt"


def _is_xlsx(data: bytes) -> bool:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = set(archive.namelist())
    except zipfile.BadZipFile:
        return False
    return "xl/workbook.xml" in names and "[Content_Types].xml" in names


def _decode_text(data: bytes):
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return None
    if _CONTROL_CHARS.search(text):
        return None
    return text


def _is_eml(text: str) -> bool:
    head = "\n".join(text.splitlines()[:20])
    return bool(_EML_HEADER.search(head))


def _is_csv(text: str) -> bool:
    """Strict parse: a header with at least two named columns, and every row the same width."""
    try:
        rows = list(csv.reader(io.StringIO(text, newline="")))
    except csv.Error:
        return False
    if not rows or len(rows[0]) < 2 or not all(rows[0]):
        return False
    width = len(rows[0])
    return all(len(row) == width for row in rows)


def _extract(kind: str, data: bytes) -> str:
    if kind == "pdf":
        try:
            reader = PdfReader(io.BytesIO(data))
            return "\n".join((page.extract_text() or "") for page in reader.pages)
        except Exception as error:  # any parser failure means the PDF cannot be read
            raise EvidenceRejected("PDF_UNREADABLE", "This PDF could not be read.") from error
    if kind in ("txt", "csv"):
        return data.decode("utf-8")
    if kind == "eml":
        message = email.message_from_bytes(data, policy=policy.default)
        body = message.get_body(preferencelist=("plain",))
        return body.get_content() if body is not None else ""
    return ""
