import csv
import hashlib
from datetime import UTC, datetime
from io import BytesIO, StringIO
from pathlib import Path

from openpyxl import load_workbook

from app.repositories.leases import OperationLeases

PIPELINE_VERSION = "row-parent-char350-overlap60-v1"


def digest(text):
    return hashlib.sha256(text.encode() if isinstance(text, str) else text).hexdigest()


def _table_entry(path, sheet, number, headers, values):
    fields = {
        header: str(value).strip()
        for header, value in zip(headers, values, strict=False)
        if value is not None and str(value).strip()
    }
    if not fields:
        return None
    return {
        "id": f"{sheet}:{number}",
        "file": path.name,
        "sheet": sheet,
        "row": number,
        "fields": fields,
        "text": "；".join(f"{key}：{value}" for key, value in fields.items()),
        "reviewed": False,
    }


def parse_source(path, raw):
    """Spreadsheet rows are complete parent records; Markdown paragraphs are sections."""
    extension = path.suffix.lower()
    if extension == ".xlsx":
        workbook = load_workbook(BytesIO(raw), read_only=True, data_only=True)
        try:
            for sheet in workbook:
                rows = sheet.iter_rows(values_only=True)
                header = next(rows, ())
                headers = [
                    str(
                        value
                        or (
                            "口语"
                            if sheet.title == "险种口语速查" and index == 0
                            else f"列{index + 1}"
                        )
                    )
                    for index, value in enumerate(header)
                ]
                for number, values in enumerate(rows, 2):
                    entry = _table_entry(path, sheet.title, number, headers, values)
                    if entry:
                        yield entry
        finally:
            workbook.close()
    elif extension == ".csv":
        rows = csv.reader(StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
        headers = [value.strip() for value in next(rows, ())]
        if not headers or "" in headers or len(headers) != len(set(headers)):
            raise ValueError("CSV 表头必须非空且唯一")
        number = rows.line_num + 1
        for values in rows:
            if values and len(values) != len(headers):
                raise ValueError(f"CSV 第 {number} 行的字段数量与表头不一致")
            entry = _table_entry(path, path.stem, number, headers, values)
            if entry:
                yield entry
            number = rows.line_num + 1
    elif extension in (".md", ".txt"):
        section, lines, start = "正文", [], 1
        for number, line in enumerate(raw.decode("utf-8-sig").splitlines() + ["# EOF"], 1):
            if line.startswith("#"):
                if lines:
                    yield {
                        "id": f"{section}:{start}",
                        "file": path.name,
                        "sheet": section,
                        "row": start,
                        "fields": {},
                        "text": "\n".join(lines).strip(),
                        "reviewed": False,
                    }
                section, lines, start = line.lstrip("# "), [], number + 1
            elif line.strip() or lines:
                lines.append(line)
    else:
        raise ValueError("知识导入支持 .xlsx、.csv、.md 和 .txt")


class IngestionService:
    def __init__(self, repository, vectors, embedding, objects):
        self.repo, self.vectors, self.embedding, self.objects = (
            repository,
            vectors,
            embedding,
            objects,
        )
        self.leases = OperationLeases(repository.db)

    def ingest(self, path, *, approval=None):
        path = Path(path).resolve(strict=True)
        raw = path.read_bytes()
        checksum, source_id = digest(raw), digest(path.name)
        if approval and approval["checksum"] != checksum:
            raise ValueError("审核摘要与知识文件的 SHA-256 不一致")
        revision_id = digest(
            source_id
            + checksum
            + self.embedding.name
            + PIPELINE_VERSION
            + ("-reviewed" if approval else "")
        )
        with self.leases.acquire("knowledge:" + source_id, seconds=1800):
            active = next((s for s in self.repo.active() if s["id"] == source_id), None)
            if (
                active
                and active["active_revision"] == revision_id
                and self.vectors.count(revision_id) > 0
            ):
                return {
                    "status": "unchanged",
                    "source_id": source_id,
                    "revision_id": revision_id,
                }
            # Parse the exact bytes covered by the checksum and kept in object storage.
            entries = list(parse_source(path, raw))
            if not entries:
                raise ValueError("知识文件没有可导入的文本")
            parents, children, texts = [], [], []
            for entry in entries:
                entry["reviewed"] = bool(approval)
                parent_id = digest(source_id + revision_id + entry["id"])
                parents.append(
                    {
                        "id": parent_id,
                        "revision_id": revision_id,
                        "source_id": source_id,
                        "sheet": entry["sheet"],
                        "row_number": entry["row"],
                        "text": entry["text"],
                        "data": entry,
                        "reviewed": entry["reviewed"],
                    }
                )
                for position in range(0, len(entry["text"]), 290):
                    texts.append(entry["sheet"] + "\n" + entry["text"][position : position + 350])
                    children.append(
                        {
                            "id": digest(parent_id + str(position)),
                            "parent_id": parent_id,
                            "source_id": source_id,
                            "revision_id": revision_id,
                        }
                    )
            key = f"knowledge/{source_id}/{checksum}/{path.name}"
            self.objects.put(key, raw, "application/octet-stream")
            self.repo.begin_revision(
                {
                    "id": source_id,
                    "filename": path.name,
                    "checksum": checksum,
                    "object_key": key,
                    "active_revision": None,
                    "updated_at": datetime.now(UTC),
                },
                {
                    "id": revision_id,
                    "source_id": source_id,
                    "status": "indexing",
                    "embedding_model": self.embedding.name,
                    "parent_count": len(parents),
                    "child_count": len(children),
                    "created_at": datetime.now(UTC),
                },
                parents,
            )
            try:
                embeddings = self.embedding.documents(texts)
                for child, vector in zip(children, embeddings, strict=True):
                    child["vector"] = vector
                self.vectors.upsert(children)
                if self.vectors.count(revision_id) != len(children):
                    raise RuntimeError("Milvus 向量数量校验失败，旧版本继续服务")
                self.repo.activate(source_id, revision_id, checksum, key, approval=approval)
            except Exception:
                self.repo.failed(revision_id)
                raise
            return {
                "status": "ready",
                "source_id": source_id,
                "revision_id": revision_id,
                "parents": len(parents),
                "children": len(children),
            }
