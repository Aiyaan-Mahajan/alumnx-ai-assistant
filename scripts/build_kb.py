"""Download the Alumnx Knowledge Base (public Google Doc) and save it as Markdown.

Usage: python scripts/build_kb.py [saved_page.html]
Tables become "header: value" style rows, so prices and plans stay attached to
the right program when the text is split into sections.
"""
import re
import sys
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

DOC_ID = "12lz4L7rbOod86ouZ_ir5pd_uwySbnuw6uUKwNaZcd84"
OUT = Path(__file__).resolve().parent.parent / "knowledge" / "alumnx_kb.md"


class DocParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.out, self.buf = [], []
        self.table = self.row = None
        self.cell_depth = self.skip = 0

    def flush(self, prefix=""):
        text = re.sub(r"[ \t\xa0]+", " ", "".join(self.buf)).strip()
        self.buf = []
        if text:
            self.out.append(prefix + text)

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "title"):
            self.skip += 1
        elif tag == "table":
            self.flush()
            self.table = []
        elif tag == "tr" and self.table is not None:
            self.row = []
        elif tag == "td":
            self.buf, self.cell_depth = [], 1
        elif tag in ("p", "li", "br") and self.cell_depth:
            if "".join(self.buf).strip():
                self.buf.append("; " if tag == "li" else " ")
        elif tag in ("p", "li", "h1", "h2", "h3"):
            self.flush()

    def handle_endtag(self, tag):
        if tag in ("script", "style", "title"):
            self.skip -= 1
        elif tag == "td" and self.row is not None:
            self.row.append(re.sub(r"\s+", " ", "".join(self.buf)).strip())
            self.buf, self.cell_depth = [], 0
        elif tag == "tr" and self.table is not None and self.row is not None:
            if any(self.row):
                self.table.append(self.row)
            self.row = None
        elif tag == "table" and self.table is not None:
            self.emit_table()
            self.table = None
        elif self.cell_depth:
            return
        elif tag in ("h1", "h2", "h3"):
            self.flush("#" * int(tag[1]) + " ")
        elif tag == "li":
            self.flush("- ")
        elif tag == "p":
            self.flush()

    def handle_data(self, data):
        if not self.skip:
            self.buf.append(data)

    def emit_table(self):
        rows = self.table
        if len(rows) > 1 and len(rows[0]) >= 3:
            head = rows[0]
            for r in rows[1:]:
                cells = [f"{h}: {c}" if h and i else c for i, (h, c) in enumerate(zip(head, r)) if c]
                self.out.append("- " + " | ".join(cells))
        else:
            for r in rows:
                self.out.append("- " + " | ".join(c for c in r if c))


def main():
    if len(sys.argv) > 1:
        page = Path(sys.argv[1]).read_text(encoding="utf-8")
    else:
        url = f"https://docs.google.com/document/d/{DOC_ID}/mobilebasic"
        page = urllib.request.urlopen(url, timeout=30).read().decode("utf-8")
    parser = DocParser()
    parser.feed(page)
    parser.flush()
    text = "\n".join(parser.out)
    start = text.find("# 1. ")
    if start < 0:
        sys.exit("Unexpected document layout: section 1 not found. Knowledge Base left unchanged.")
    OUT.write_text(text[start:] + "\n", encoding="utf-8")
    print(f"Saved {OUT} ({len(text) - start} characters)")


if __name__ == "__main__":
    main()
