from __future__ import annotations

import base64
import csv
import json
import pickle
import re
import uuid
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

from flask import Flask, jsonify, request

from app import MAX_UPLOAD_BYTES, content_type_for, convert_input


app = Flask(__name__)


@app.get("/api/index")
@app.get("/health")
def health():
    return jsonify({"status": "ok"})


@app.post("/api/index")
@app.post("/convert")
def convert():
    try:
        upload = request.files.get("file")
        if upload is None or not upload.filename:
            raise ValueError("Choose a file to convert.")

        data = upload.read(MAX_UPLOAD_BYTES + 1)
        if not data or len(data) > MAX_UPLOAD_BYTES:
            raise ValueError("File must be smaller than 3 MB.")

        filename = Path(upload.filename).name
        output_format = request.form.get("outputFormat", "markdown")
        markdown, structured, input_format = convert_input(
            data, filename, request.form.get("inputFormat", "auto")
        )

        conversion_id = uuid.uuid4().hex
        stem = re.sub(r"[^A-Za-z0-9_-]+", "-", Path(filename).stem).strip("-") or "converted"
        if output_format == "markdown":
            output_name = f"{stem}-{conversion_id[:8]}.md"
            output_data = markdown.encode("utf-8")
        elif output_format == "pickle":
            output_name = f"{stem}-{conversion_id[:8]}.pkl"
            output_data = pickle.dumps(
                {
                    "schema": "fileforge.document.v1",
                    "source_filename": filename,
                    "source_format": input_format,
                    "created_at": datetime.now(timezone.utc).isoformat(),
                    "markdown": markdown,
                    "data": structured,
                },
                protocol=4,
            )
        else:
            raise ValueError("Unsupported output format.")

        preview = markdown[:12000]
        if len(markdown) > len(preview):
            preview += "\n\n_Preview truncated._"
        return jsonify(
            {
                "fileName": filename,
                "inputFormat": input_format,
                "outputFormat": output_format,
                "outputName": output_name,
                "downloadData": base64.b64encode(output_data).decode("ascii"),
                "contentType": content_type_for(Path(output_name)),
                "preview": preview,
                "size": len(output_data),
            }
        )
    except (ValueError, json.JSONDecodeError, ET.ParseError, csv.Error) as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception:
        return jsonify({"error": "Conversion failed. Check the file and selected format."}), 400
