from __future__ import annotations

import base64
import csv
import html
import io
import json
import os
import pickle
import re
import sys
import uuid
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email import policy
from email.parser import BytesParser
from html.parser import HTMLParser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from openpyxl import load_workbook
from pypdf import PdfReader


BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "public"
OUTPUT_DIR = BASE_DIR / "outputs"
LOG_PATH = BASE_DIR / "server.err.log"
PORT = int(os.environ.get("PORT", "8000"))
MAX_UPLOAD_BYTES = 3 * 1024 * 1024

INPUT_FORMATS = {
    "markdown": {".md", ".markdown"},
    "text": {".txt", ".log"},
    "csv": {".csv", ".tsv"},
    "json": {".json"},
    "xml": {".xml"},
    "excel": {".xlsx", ".xlsm"},
    "html": {".html", ".htm"},
    "pdf": {".pdf"},
}


def decode_text(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-16", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def clean_title(filename: str) -> str:
    title = Path(filename).stem.replace("_", " ").replace("-", " ").strip()
    return re.sub(r"\s+", " ", title).title() or "Converted Document"


def escape_cell(value) -> str:
    if value is None:
        return ""
    return str(value).replace("\\", "\\\\").replace("|", "\\|").replace("\r", "").replace("\n", "<br>")


def table_to_markdown(rows: list[list[object]]) -> str:
    if not rows:
        return "_No data found._"
    width = max(len(row) for row in rows)
    padded = [list(row) + [""] * (width - len(row)) for row in rows]
    header = padded[0]
    body = padded[1:]
    lines = [
        "| " + " | ".join(escape_cell(value) for value in header) + " |",
        "| " + " | ".join("---" for _ in range(width)) + " |",
    ]
    lines.extend("| " + " | ".join(escape_cell(value) for value in row) + " |" for row in body)
    return "\n".join(lines)


def parse_delimited(data: bytes, filename: str) -> tuple[str, object]:
    text = decode_text(data)
    delimiter = "\t" if Path(filename).suffix.lower() == ".tsv" else ","
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
        delimiter = dialect.delimiter
    except csv.Error:
        pass
    rows = [row for row in csv.reader(io.StringIO(text), delimiter=delimiter)]
    return table_to_markdown(rows), rows


def parse_json(data: bytes) -> tuple[str, object]:
    parsed = json.loads(decode_text(data))
    if isinstance(parsed, list) and parsed and all(isinstance(item, dict) for item in parsed):
        columns = list(dict.fromkeys(key for item in parsed for key in item))
        rows = [columns] + [[item.get(column, "") for column in columns] for item in parsed]
        return table_to_markdown(rows), parsed
    if isinstance(parsed, dict) and parsed and all(not isinstance(value, (dict, list)) for value in parsed.values()):
        rows = [["Key", "Value"]] + [[key, value] for key, value in parsed.items()]
        return table_to_markdown(rows), parsed
    pretty = json.dumps(parsed, indent=2, ensure_ascii=False)
    return f"```json\n{pretty}\n```", parsed


def xml_lines(element: ET.Element, level: int = 0) -> list[str]:
    tag = element.tag.split("}")[-1]
    details = [f'{key}="{value}"' for key, value in element.attrib.items()]
    text = (element.text or "").strip()
    if text:
        details.append(text)
    suffix = f": {'; '.join(details)}" if details else ""
    lines = [f"{'  ' * level}- **{tag}**{suffix}"]
    for child in element:
        lines.extend(xml_lines(child, level + 1))
    return lines


def element_to_dict(element: ET.Element) -> dict:
    return {
        "tag": element.tag.split("}")[-1],
        "attributes": dict(element.attrib),
        "text": (element.text or "").strip(),
        "children": [element_to_dict(child) for child in element],
    }


def parse_xml(data: bytes) -> tuple[str, object]:
    root = ET.fromstring(data)
    return "\n".join(xml_lines(root)), element_to_dict(root)


def parse_excel(data: bytes) -> tuple[str, object]:
    workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    sections = []
    sheets: dict[str, list[list[object]]] = {}
    try:
        for worksheet in workbook.worksheets:
            rows = [list(row) for row in worksheet.iter_rows(values_only=True)]
            while rows and all(value is None for value in rows[-1]):
                rows.pop()
            sheets[worksheet.title] = rows
            sections.append(f"## {worksheet.title}\n\n{table_to_markdown(rows)}")
    finally:
        workbook.close()
    return "\n\n".join(sections), sheets


class MarkdownHTMLParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts: list[str] = []
        self.href_stack: list[str] = []

    def handle_starttag(self, tag: str, attrs):
        attrs_dict = dict(attrs)
        if re.fullmatch(r"h[1-6]", tag):
            self.parts.append("\n\n" + "#" * int(tag[1]) + " ")
        elif tag in {"p", "div", "section", "article"}:
            self.parts.append("\n\n")
        elif tag == "br":
            self.parts.append("  \n")
        elif tag == "li":
            self.parts.append("\n- ")
        elif tag in {"strong", "b"}:
            self.parts.append("**")
        elif tag in {"em", "i"}:
            self.parts.append("*")
        elif tag == "code":
            self.parts.append("`")
        elif tag == "a":
            self.href_stack.append(attrs_dict.get("href", ""))
            self.parts.append("[")

    def handle_endtag(self, tag: str):
        if tag in {"strong", "b"}:
            self.parts.append("**")
        elif tag in {"em", "i"}:
            self.parts.append("*")
        elif tag == "code":
            self.parts.append("`")
        elif tag == "a":
            href = self.href_stack.pop() if self.href_stack else ""
            self.parts.append(f"]({href})")
        elif tag in {"p", "div", "section", "article"} or re.fullmatch(r"h[1-6]", tag):
            self.parts.append("\n")

    def handle_data(self, data: str):
        self.parts.append(data)

    def markdown(self) -> str:
        text = "".join(self.parts)
        text = re.sub(r"[ \t]+\n", "\n", text)
        return re.sub(r"\n{3,}", "\n\n", text).strip()


def parse_html(data: bytes) -> tuple[str, object]:
    source = decode_text(data)
    parser = MarkdownHTMLParser()
    parser.feed(source)
    return parser.markdown(), {"html": source}


def parse_pdf(data: bytes) -> tuple[str, object]:
    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        try:
            if reader.decrypt("") == 0:
                raise ValueError("Password-protected PDFs are not supported.")
        except Exception as exc:
            raise ValueError("Password-protected PDFs are not supported.") from exc

    pages = []
    sections = []
    for page_number, page in enumerate(reader.pages, start=1):
        text = (page.extract_text() or "").strip()
        pages.append({"page": page_number, "text": text})
        if text:
            sections.append(f"## Page {page_number}\n\n{text}")

    if not sections:
        raise ValueError(
            "No selectable text was found in this PDF. Scanned PDFs need OCR before conversion."
        )
    return "\n\n".join(sections), {"pages": pages, "page_count": len(pages)}


def detect_format(filename: str) -> str:
    extension = Path(filename).suffix.lower()
    for format_name, extensions in INPUT_FORMATS.items():
        if extension in extensions:
            return format_name
    raise ValueError(f"Unsupported file extension: {extension or '(none)'}")


def convert_input(data: bytes, filename: str, input_format: str) -> tuple[str, object, str]:
    detected = detect_format(filename)
    selected = detected if input_format == "auto" else input_format
    if selected not in INPUT_FORMATS:
        raise ValueError("Unsupported input format.")
    if input_format != "auto" and Path(filename).suffix.lower() not in INPUT_FORMATS[selected]:
        raise ValueError(f"The selected {selected} format does not match the uploaded file.")

    if selected == "csv":
        markdown, structured = parse_delimited(data, filename)
    elif selected == "json":
        markdown, structured = parse_json(data)
    elif selected == "xml":
        markdown, structured = parse_xml(data)
    elif selected == "excel":
        markdown, structured = parse_excel(data)
    elif selected == "html":
        markdown, structured = parse_html(data)
    elif selected == "pdf":
        markdown, structured = parse_pdf(data)
    else:
        markdown = decode_text(data).strip()
        structured = {"text": markdown}

    title = clean_title(filename)
    if selected != "markdown":
        markdown = f"# {title}\n\n{markdown}".strip() + "\n"
    return markdown, structured, selected


def parse_multipart(body: bytes, content_type: str) -> tuple[str, bytes, dict[str, str]]:
    message = BytesParser(policy=policy.default).parsebytes(
        f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode() + body
    )
    fields: dict[str, str] = {}
    filename = ""
    file_data = b""
    for part in message.iter_parts():
        name = part.get_param("name", header="content-disposition")
        part_filename = part.get_filename()
        payload = part.get_payload(decode=True) or b""
        if part_filename:
            filename = Path(part_filename).name
            file_data = payload
        elif name:
            fields[name] = decode_text(payload).strip()
    if not filename:
        raise ValueError("Choose a file to convert.")
    return filename, file_data, fields


def content_type_for(path: Path) -> str:
    return {
        ".html": "text/html; charset=utf-8",
        ".css": "text/css; charset=utf-8",
        ".js": "application/javascript; charset=utf-8",
        ".md": "text/markdown; charset=utf-8",
        ".pkl": "application/octet-stream",
    }.get(path.suffix.lower(), "application/octet-stream")


class ConverterHandler(BaseHTTPRequestHandler):
    server_version = "FileForge/1.0"

    def log_message(self, format, *args):
        return

    def do_GET(self):
        try:
            path = self.path.split("?", 1)[0]
            if path in {"/", "/index.html"}:
                self.serve_file(STATIC_DIR / "index.html")
            elif path.startswith("/static/"):
                filename = Path(path.removeprefix("/static/")).name
                self.serve_file(STATIC_DIR / filename)
            elif path in {"/app.js", "/styles.css"}:
                self.serve_file(STATIC_DIR / Path(path).name)
            elif path.startswith("/download/"):
                filename = Path(path.removeprefix("/download/")).name
                self.serve_file(OUTPUT_DIR / filename, download=True)
            elif path == "/health":
                self.send_json({"status": "ok"})
            else:
                self.send_error(HTTPStatus.NOT_FOUND)
        except Exception as exc:
            log_error("GET", exc)
            self.send_json({"error": "Unable to complete the request."}, status=500)

    def do_POST(self):
        try:
            if self.path != "/convert":
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0 or length > MAX_UPLOAD_BYTES:
                raise ValueError("File must be smaller than 3 MB.")

            filename, data, fields = parse_multipart(
                self.rfile.read(length), self.headers.get("Content-Type", "")
            )
            output_format = fields.get("outputFormat", "markdown")
            markdown, structured, input_format = convert_input(
                data, filename, fields.get("inputFormat", "auto")
            )

            conversion_id = uuid.uuid4().hex
            stem = re.sub(r"[^A-Za-z0-9_-]+", "-", Path(filename).stem).strip("-") or "converted"
            if output_format == "markdown":
                output_name = f"{stem}-{conversion_id[:8]}.md"
                output_data = markdown.encode("utf-8")
            elif output_format == "pickle":
                output_name = f"{stem}-{conversion_id[:8]}.pkl"
                package = {
                    "schema": "fileforge.document.v1",
                    "source_filename": filename,
                    "source_format": input_format,
                    "created_at": datetime.now(timezone.utc).isoformat(),
                    "markdown": markdown,
                    "data": structured,
                }
                output_data = pickle.dumps(package, protocol=4)
            else:
                raise ValueError("Unsupported output format.")

            OUTPUT_DIR.mkdir(exist_ok=True)
            (OUTPUT_DIR / output_name).write_bytes(output_data)
            preview = markdown[:12000]
            if len(markdown) > len(preview):
                preview += "\n\n_Preview truncated._"
            self.send_json(
                {
                    "fileName": filename,
                    "inputFormat": input_format,
                    "outputFormat": output_format,
                    "outputName": output_name,
                    "downloadUrl": f"/download/{output_name}",
                    "downloadData": base64.b64encode(output_data).decode("ascii"),
                    "contentType": content_type_for(Path(output_name)),
                    "preview": preview,
                    "size": len(output_data),
                }
            )
        except (ValueError, json.JSONDecodeError, ET.ParseError, csv.Error) as exc:
            self.send_json({"error": str(exc)}, status=400)
        except Exception as exc:
            log_error("POST", exc)
            self.send_json({"error": "Conversion failed. Check the file and selected format."}, status=400)

    def serve_file(self, path: Path, download: bool = False):
        if not path.exists() or not path.is_file():
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        data = path.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type_for(path))
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        if download:
            self.send_header("Content-Disposition", f'attachment; filename="{html.escape(path.name)}"')
        self.end_headers()
        self.wfile.write(data)

    def send_json(self, payload: dict, status: int = 200):
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def log_error(area: str, exc: Exception):
    with LOG_PATH.open("a", encoding="utf-8") as handle:
        handle.write(f"{datetime.now().isoformat()} {area}: {type(exc).__name__}: {exc}\n")


def main():
    STATIC_DIR.mkdir(exist_ok=True)
    OUTPUT_DIR.mkdir(exist_ok=True)
    server = ThreadingHTTPServer(("127.0.0.1", PORT), ConverterHandler)
    if sys.stdout:
        print(f"FileForge running at http://127.0.0.1:{PORT}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
