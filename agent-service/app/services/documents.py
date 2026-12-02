import io
from pathlib import Path
from uuid import uuid4

from PIL import Image, UnidentifiedImageError

from app.core.exceptions import ApplicationError
from app.domain.rules import editable, invalidate, require, stage_or_resume
from app.models import IdentityInput, VehicleInput, now
from app.repositories import audit

DOCUMENTS = {
    "license_front": "行驶证正页",
    "license_back": "行驶证副页",
    "id_front": "身份证人像面",
    "id_back": "身份证国徽面",
    "inspection_photo": "检车照片",
    "inspection_video": "验车视频",
    "transfer_proof": "过户凭证",
}


def validate_file(kind, content, max_bytes):
    require(kind in DOCUMENTS, "不支持的材料类型", 422)
    require(0 < len(content) <= max_bytes, "文件为空或超过20MB限制", 413)
    if kind == "inspection_video":
        require(content[4:8] == b"ftyp", "验车视频请使用 MP4 文件", 422)
        return ".mp4", "video/mp4"
    try:
        with Image.open(io.BytesIO(content)) as img:
            fmt = img.format
            require(img.width * img.height <= 40_000_000, "图片尺寸过大", 422)
            img.verify()
        require(fmt in ("JPEG", "PNG", "WEBP"), "请上传 JPG、PNG 或 WebP 图片", 422)
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ApplicationError("图片无法读取，请重新上传清晰图片", 422) from exc
    return {
        "JPEG": (".jpg", "image/jpeg"),
        "PNG": (".png", "image/png"),
        "WEBP": (".webp", "image/webp"),
    }[fmt]


class DocumentService:
    def __init__(self, repo, provider, store, settings):
        self.repo, self.provider, self.store, self.settings = (
            repo,
            provider,
            store,
            settings,
        )

    def upload(self, case_id, actor, kind, filename, content):
        self.repo.get(case_id, actor)
        suffix, mime = validate_file(kind, content, self.settings.max_upload_bytes)
        file_id = uuid4().hex
        key = f"documents/{case_id}/{file_id}{suffix}"
        uploaded = False
        try:
            with self.repo.edit(case_id, actor, "document_uploaded") as case:
                editable(case)
                if kind in ("id_front", "id_back"):
                    require(case["plan_confirmed"], "请先确认投保方案，再上传身份证")
                if kind.startswith("inspection_"):
                    require(case["stage"] in ("inspection", "human"), "当前无需验车补件")
                ocr = (
                    self.provider.ocr(kind, content, case)
                    if kind.startswith(("license_", "id_"))
                    else {"fields": {}, "demo": self.provider.mode == "demo"}
                )
                require(isinstance(ocr.get("fields"), dict), "OCR 返回格式无效", 502)
                self.store.put(key, content, mime)
                uploaded = True
                case["documents"][kind] = {
                    "id": file_id,
                    "kind": kind,
                    "name": Path(filename or "材料").name[:100],
                    "mime": mime,
                    "size": len(content),
                    "object_key": key,
                    "uploaded_at": now(),
                    "ocr": ocr,
                }
                if kind.startswith("license"):
                    invalidate(case)
                    case["vehicle_confirmed"] = case["plan_confirmed"] = False
                    case["vehicle"].update(
                        {k: v for k, v in ocr["fields"].items() if k in VehicleInput.model_fields}
                    )
                    stage_or_resume(case, "collect")
                elif kind.startswith("id_"):
                    invalidate(case)
                    case["identity_confirmed"] = False
                    case["identity"].update(
                        {k: v for k, v in ocr["fields"].items() if k in IdentityInput.model_fields}
                    )
                    stage_or_resume(case, "identity")
                self.repo.event(case, "upload", DOCUMENTS[kind])
                if ocr.get("demo"):
                    note = "演示 OCR 已填入样例信息，请逐项核对。"
                elif ocr.get("source") == "manual":
                    note = "识别服务未启用，请手动填写并核对信息后继续。"
                elif ocr.get("source"):
                    note = "已通过识别服务填入信息，请逐项核对，识别有误可直接修改。"
                else:
                    note = "请核对识别信息。"
                self.repo.message(
                    case,
                    "assistant",
                    f"已收到{DOCUMENTS[kind]}。{note}"
                    if "needs_review" in ocr or ocr.get("source")
                    else f"已收到{DOCUMENTS[kind]}。可继续提交核保。",
                )
            return case
        except Exception:
            if uploaded:
                self.store.remove(key)
            raise

    def download(self, case_id, actor, kind):
        case = self.repo.get(case_id, actor)
        require(kind in case["documents"], "材料不存在", 404)
        document = case["documents"][kind]
        content = self.store.read(document["object_key"])
        with self.repo.db.engine.begin() as connection:
            audit.record(
                connection,
                actor,
                "document_downloaded",
                case_id=case_id,
                evidence={"document_id": document["id"], "kind": kind},
            )
        return document, content
