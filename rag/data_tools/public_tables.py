"""Offline, allowlisted public PDF ingestion. Run in the isolated Docling environment."""

import argparse
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

MANIFEST = Path(__file__).with_suffix(".json")
PARSER = "2.159.1"
SCHEMA = "finvision.public-grid.v1"


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf8", dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            json.dump(data, f, ensure_ascii=False)
            f.close()
            tmp.replace(path)
        finally:
            f.close()
            tmp.unlink(missing_ok=True)


def catalog():
    entries = json.loads(MANIFEST.read_text(encoding="utf8"))
    for entry in entries.values():
        u = urlsplit(entry["url"])
        if u.scheme != "https" or not u.path.lower().endswith(".pdf") or u.username or u.port:
            raise ValueError("Expected a public HTTPS PDF")
    return entries


@dataclass(frozen=True)
class Grid:
    document: str
    page: int
    index: int
    heading: str
    ar: str
    headers: int
    rows: tuple[tuple[str, ...], ...]
    version: str

    @property
    def key(self):
        return f"{self.document}:p{self.page}:t{self.index + 1}"

    @classmethod
    def checked(cls, doc, spec, rows):
        if not isinstance(rows, list) or not 1 <= spec["headers"] < len(rows) <= 500:
            raise ValueError("Missing table headers or body")
        width = len(rows[0])
        if not 2 <= width <= 100 or any(
            not isinstance(r, list)
            or len(r) != width
            or any(not isinstance(v, str) or len(v) > 4000 for v in r)
            for r in rows
        ):
            raise ValueError("Invalid rectangular grid")
        if digest(rows) != spec["grid_sha256"]:
            raise ValueError(f"{doc}: changed grid requires independent review")
        return cls(
            doc,
            spec["page"],
            spec["index"],
            spec["heading"],
            spec["ar"],
            spec["headers"],
            tuple(map(tuple, rows)),
            spec["grid_sha256"],
        )


def materialize(table, page):
    if table["label"] != "table" or [p["page_no"] for p in table["prov"]] != [page]:
        raise ValueError("Review multi-page or misplaced table before publishing")
    data = table["data"]
    nr, nc = data["num_rows"], data["num_cols"]
    if not 1 <= nr <= 500 or not 1 <= nc <= 100:
        raise ValueError("Unsafe table dimensions")
    rows = [[None] * nc for _ in range(nr)]
    for cell in data["table_cells"]:
        top, bottom = cell["start_row_offset_idx"], cell["end_row_offset_idx"]
        left, right = cell["start_col_offset_idx"], cell["end_col_offset_idx"]
        if (
            not 0 <= top < bottom <= nr
            or not 0 <= left < right <= nc
            or (bottom - top, right - left) != (cell["row_span"], cell["col_span"])
        ):
            raise ValueError("Invalid cell span")
        for i in range(top, bottom):
            for j in range(left, right):
                if rows[i][j] is not None:
                    raise ValueError("Overlapping cells")
                rows[i][j] = cell["text"]
    return [[v or "" for v in row] for row in rows]


def page_key(meta, page):
    return digest([SCHEMA, PARSER, meta["sha256"], page, "text-layer"])


def extract(folder, output):
    from importlib.metadata import version

    if version("docling") != PARSER:
        raise RuntimeError("Use the reviewed Docling version")
    converter = None
    for doc, meta in catalog().items():
        pdf = folder / (doc + ".pdf")
        if not pdf.exists():
            continue
        with pdf.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != meta["sha256"]:
                raise ValueError(f"{doc}: source version has changed")
        for page in sorted({spec["page"] for spec in meta["tables"]}):
            file = output / (page_key(meta, page) + ".json")
            if file.exists():
                tables = json.loads(file.read_text(encoding="utf8"))
            else:
                if converter is None:
                    from docling.document_converter import DocumentConverter, PdfFormatOption
                    from docling.datamodel.base_models import InputFormat
                    from docling.datamodel.pipeline_options import PdfPipelineOptions

                    options = PdfPipelineOptions(do_ocr=False, do_table_structure=True)
                    converter = DocumentConverter(
                        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)}
                    )
                result = converter.convert(pdf, page_range=(page, page)).document
                tables = [a.model_dump(mode="json") for a in result.tables]
            for spec in meta["tables"]:
                if spec["page"] == page:
                    Grid.checked(doc, spec, materialize(tables[spec["index"]], page))
            print(doc, page, "reused" if file.exists() else "verified", flush=True)
            if not file.exists():
                save(file, tables)


def read_grids(folder):
    for doc, meta in catalog().items():
        for spec in meta["tables"]:
            page = spec["page"]
            path = folder / (page_key(meta, page) + ".json")
            tables = json.loads(path.read_text(encoding="utf8"))
            yield Grid.checked(doc, spec, materialize(tables[spec["index"]], page))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("pdf_folder", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument(
        "--download", action="store_true", help="Fetch missing public PDFs pinned by the manifest"
    )
    args = cli.parse_args()
    if args.download:
        from urllib.request import urlopen

        args.pdf_folder.mkdir(parents=True, exist_ok=True)
        for doc, meta in catalog().items():
            path = args.pdf_folder / (doc + ".pdf")
            if path.exists():
                continue
            with urlopen(meta["url"], timeout=35) as response:
                content = response.read(20 * 1024 * 1024 + 1)
            if len(content) > 20 * 1024 * 1024 or hashlib.sha256(content).hexdigest() != meta["sha256"]:
                raise ValueError(f"{doc}: review new publication before use")
            with path.open("xb") as stream:
                stream.write(content)
    extract(args.pdf_folder, args.output)
    print("Verified", len(list(read_grids(args.output))), "public tables")
