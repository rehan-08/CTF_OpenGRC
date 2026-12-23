#!/usr/bin/env python
"""Render the walkthrough markdown to a Word document.

CI helper: converts docs/ci-and-stack-walkthrough.md into a .docx so the
explanation can be shared as a downloadable document. Only the constructs the
markdown file uses are supported (headings, paragraphs, bullets, numbered
items kept as plain text, pipe tables, `code` and **bold** spans).
"""
from __future__ import annotations

import re
import sys

from docx import Document
from docx.shared import Inches, Pt

MONO = "Courier New"
BODY = "Calibri"


def add_runs(paragraph, text: str) -> None:
    """Add runs to a paragraph, honouring `code` and **bold** spans."""
    tokens = re.split(r"(`[^`]*`|\*\*[^*]+\*\*)", text)
    for token in tokens:
        if not token:
            continue
        if token.startswith("`") and token.endswith("`"):
            run = paragraph.add_run(token[1:-1])
            run.font.name = MONO
            run.font.size = Pt(10)
        elif token.startswith("**") and token.endswith("**"):
            run = paragraph.add_run(token[2:-2])
            run.bold = True
        else:
            paragraph.add_run(token)


def add_table(doc: Document, rows: list[list[str]]) -> None:
    table = doc.add_table(rows=len(rows), cols=len(rows[0]))
    table.style = "Table Grid"
    for r, row in enumerate(rows):
        for c, cell in enumerate(row):
            target = table.cell(r, c)
            target.text = ""
            paragraph = target.paragraphs[0]
            add_runs(paragraph, cell)
            for run in paragraph.runs:
                run.font.size = Pt(9)
                if r == 0:
                    run.bold = True
    doc.add_paragraph()


def convert(md_path: str, docx_path: str) -> None:
    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = BODY
    style.font.size = Pt(11)
    for section in doc.sections:
        section.left_margin = section.right_margin = Inches(0.8)

    lines = open(md_path, encoding="utf-8").read().splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if not stripped:
            i += 1
            continue
        if stripped.startswith("|"):
            rows: list[list[str]] = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if not all(set(c) <= {"-", ":", ""} for c in cells):
                    rows.append(cells)
                i += 1
            if rows:
                width = max(len(r) for r in rows)
                rows = [r + [""] * (width - len(r)) for r in rows]
                add_table(doc, rows)
            continue
        if stripped.startswith("### "):
            doc.add_heading(stripped[4:], level=2)
        elif stripped.startswith("## "):
            doc.add_heading(stripped[3:], level=1)
        elif stripped.startswith("# "):
            doc.add_heading(stripped[2:], level=0)
        elif stripped.startswith("- "):
            p = doc.add_paragraph(style="List Bullet")
            add_runs(p, stripped[2:])
        elif re.match(r"^\d+\. ", stripped):
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Inches(0.25)
            add_runs(p, stripped)
        else:
            p = doc.add_paragraph()
            add_runs(p, stripped)
        i += 1

    doc.save(docx_path)


if __name__ == "__main__":
    convert(sys.argv[1], sys.argv[2])
    print(f"wrote {sys.argv[2]}")
