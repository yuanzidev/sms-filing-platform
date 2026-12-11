"""Qualification info management routes."""

import csv
import io
import re
import uuid
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Literal
from urllib.parse import quote

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
)
from fastapi.responses import StreamingResponse
from openpyxl import Workbook, load_workbook
from openpyxl.utils import get_column_letter
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy import select as sa_select
from sqlmodel import col as sql_col
from sqlmodel import select

from app.api.deps import CurrentUser, SessionDep, require_permission
from app.core.timezone import get_timezone, utcnow
from app.crud.qualification import (
    apply_managed_signature_levels,
    create_qualification,
    delete_qualification,
    get_qualification,
    get_qualifications_by_signatures,
    list_qualifications,
    matching_series_names,
    qualification_signature_key,
    reclassify_qualifications,
    update_qualification,
)
from app.models import (
    BackupImportBatch,
    BackupImportBatchDetail,
    BackupImportBatchesPublic,
    BackupImportBatchPublic,
    BackupPromotionItemPublic,
    BackupPromotionLog,
    BatchSignatureRequest,
    BatchSignatureResponse,
    FilingTask,
    GlobalSignatureLevel,
    Message,
    QualificationInfo,
    QualificationInfoCreate,
    QualificationInfoPublic,
    QualificationInfosPublic,
    QualificationInfoUpdate,
    SignatureSeriesRule,
    SignatureSeriesRuleInput,
)
from app.models.qualification_info import QualificationInfoBase
from app.services.backup_promoter import (
    format_promotion_note,
    next_day_midnight_utc,
    run_due_backup_promotions,
    sync_batch_counts,
)
from app.services.excel_image_extractor import (
    extract_cell_images_from_xlsx,
    extract_images_from_xlsx,
    upload_import_images,
)
from app.services.operation_log import log_operation
from app.services.qualification_compliance import (
    auto_compliance_reason,
    compliance_failure_reason,
)

router = APIRouter(prefix="/qualifications", tags=["qualifications"])

read_perm = Depends(require_permission("qualification:read"))
write_perm = Depends(require_permission("qualification:write"))
import_perm = Depends(require_permission("qualification:import"))

_QUALIFICATION_HEADER_TO_FIELD = {
    "企业名称": "enterprise_name",
    "单位证件类型": "cert_type",
    "单位证件号码": "cert_number",
    "APP/平台名称": "app_platform_name",
    "法人姓名": "legal_representative_name",
    "法人证件类型": "legal_representative_cert_type",
    "法人证件号码": "legal_representative_cert_number",
    "法人证件地址": "legal_representative_cert_address",
    "责任人姓名": "responsible_name",
    "责任人证件类型": "responsible_cert_type",
    "责任人证件号码": "responsible_cert_number",
    "责任人证件地址": "responsible_address",
    "责任人手机号": "responsible_phone",
    "经办人姓名": "handler_name",
    "经办人证件类型": "handler_cert_type",
    "经办人证件号码": "handler_cert_number",
    "经办人证件地址": "handler_address",
    "经办人手机号": "handler_phone",
    "短信签名": "sms_signature",
    "签名类型/来源": "signature_type",
    "是否签名校验": "signature_verified",
    "是否网关签名": "is_gateway_signature",
    "短信模板内容": "sms_template_content",
    "模板是否包含变量": "template_has_variable",
    "模板参数类型": "template_param_type",
    "模板参数长度": "template_param_length",
    "业务属性": "business_attribute",
    "业务类型": "business_type",
    "业务细类": "business_subtype",
    "具体用途": "specific_usage",
    "引流号码": "diversion_number",
    "引流号码1": "diversion_number",
    "引流号码2": "diversion_number_2",
    "引流号码类型": "diversion_number_type",
    "引流号码用途": "diversion_number_usage",
    "引流内容": "diversion_content",
    "引流链接": "diversion_short_link",
    "引流短链": "diversion_short_link",
    "引流长链": "diversion_long_link",
    "链接类型": "link_type",
    "是否包含Chatbot注册": "has_chatbot_registration",
    "Chatbot描述信息": "chatbot_description",
    "Chatbot分类": "chatbot_category",
    "资质级别": "qualification_levels",
}


def _normalize_header(header: str) -> str:
    return re.sub(r"\s+", "", header).lower()


_NORMALIZED_HEADER_TO_FIELD = {
    _normalize_header(key): field
    for key, field in _QUALIFICATION_HEADER_TO_FIELD.items()
}

_QUALIFICATION_HEADERS = [
    "企业名称",
    "单位证件号码",
    "单位证件类型",
    "单位证件图片",
    "责任人姓名",
    "责任人证件类型",
    "责任人证件号码",
    "责任人手机号",
    "责任人证件地址",
    "责任人身份证正面",
    "责任人身份证反面",
    "经办人姓名",
    "经办人证件类型",
    "经办人证件号码",
    "经办人手机号",
    "经办人证件地址",
    "经办人现场照片",
    "法人姓名",
    "法人证件类型",
    "法人证件号码",
    "法人证件地址",
    "法人身份证正面",
    "法人身份证反面",
    "短信签名",
    "签名类型/来源",
    "短信模板内容",
    "是否签名校验",
    "是否网关签名",
    "模板是否包含变量",
    "模板参数类型",
    "模板参数长度",
    "业务属性",
    "业务类型",
    "业务细类",
    "具体用途",
    "引流号码1",
    "引流号码2",
    "引流短链",
    "引流长链",
    "商标唯一性举证",
    "其他证明图片",
    "引流号码类型",
    "引流号码用途",
    "引流内容",
    "链接类型",
    "签名举证附件",
    "引流号码举证附件",
    "引流链接举证",
    "APP/平台名称",
    "是否包含Chatbot注册",
    "Chatbot描述信息",
    "Chatbot分类",
    "资质级别",
]

_QUALIFICATION_IMAGE_HEADERS = {
    "单位证件图片",
    "责任人身份证正面",
    "责任人身份证反面",
    "经办人现场照片",
    "法人身份证正面",
    "法人身份证反面",
    "商标唯一性举证",
    "其他证明图片",
    "签名举证附件",
    "引流号码举证附件",
    "引流链接举证",
}
_NORMALIZED_IMAGE_HEADERS = {_normalize_header(h) for h in _QUALIFICATION_IMAGE_HEADERS}


@router.get("/template", dependencies=[import_perm])
def download_qualification_template() -> Any:
    from openpyxl.styles import Font
    from PIL import Image, ImageDraw

    from app.services.excel_image_extractor import inject_cell_images

    wb = Workbook()
    ws = wb.active
    ws.title = "资质导入模板"

    for col_idx, header in enumerate(_QUALIFICATION_HEADERS, 1):
        ws.cell(row=1, column=col_idx, value=header)

    example_data = [
        "示例企业有限公司",
        "91110108MA01XXXXX",  # 单位证件号码
        "营业执照",  # 单位证件类型
        "",  # 单位证件图片
        "李四",  # 责任人姓名
        "身份证",  # 责任人证件类型
        "110101199001011234",  # 责任人证件号码
        "13800138000",  # 责任人手机号
        "北京市朝阳区XX路1号",  # 责任人证件地址
        "",  # 责任人身份证正面
        "",  # 责任人身份证反面
        "王五",  # 经办人姓名
        "身份证",  # 经办人证件类型
        "110101199501011234",  # 经办人证件号码
        "13900139000",  # 经办人手机号
        "北京市海淀区XX路2号",  # 经办人证件地址
        "",  # 经办人现场照片
        "张三",  # 法人姓名
        "身份证",  # 法人证件类型
        "110101199001011234",  # 法人证件号码
        "北京市朝阳区XX路1号",  # 法人证件地址
        "",  # 法人身份证正面
        "",  # 法人身份证反面
        "示例平台",  # 短信签名
        "自营签名",  # 签名类型/来源
        "您的验证码是{code}，请在5分钟内完成验证",  # 短信模板内容
        "是",  # 是否签名校验
        "否",  # 是否网关签名
        "是",  # 模板是否包含变量
        "数字",  # 模板参数类型
        "6",  # 模板参数长度
        "营销类",  # 业务属性
        "验证码",  # 业务类型
        "登录验证",  # 业务细类
        "用户登录验证",  # 具体用途
        "13800000000",  # 引流号码1
        "13900000000",  # 引流号码2
        "https://t.example.com/a1b2",  # 引流短链
        "https://example.com/campaign/detail?source=sms",  # 引流长链
        "",  # 商标唯一性举证
        "",  # 其他证明图片
        "手机号",  # 引流号码类型
        "业务联系",  # 引流号码用途
        "欢迎使用我们的服务",  # 引流内容
        "H5",  # 链接类型
        "",  # 签名举证附件
        "",  # 引流号码举证附件
        "",  # 引流链接举证
        "示例平台",  # APP/平台名称
        "否",  # 是否包含Chatbot注册
        "",  # Chatbot描述信息
        "",  # Chatbot分类
        "P0、P2",  # 资质级别
    ]
    for col_idx, val in enumerate(example_data, 1):
        ws.cell(row=2, column=col_idx, value=val)

    instructions = wb.create_sheet("填写说明")
    instructions.cell(row=1, column=1, value="Excel 导入图片填写说明").font = Font(
        bold=True, size=14
    )
    notes = [
        "1. 请勿修改表头行（第一行）的列标题",
        "2. 每条数据填写一行，从第二行开始",
        "3. 图片列（单位证件图片、身份证正面/反面等）用于存放资质证明图片",
        "4. 插入方法：右键单元格 ->「插入图片」->「放置在单元格中」-> 选择图片文件",
        "5. 也可将图片直接拖入到图片列的单元格中",
        "6. 系统会自动提取每行单元格内嵌的图片，并与对应字段关联",
        "7. 支持的图片格式：PNG、JPEG、GIF、BMP、WEBP，单张不超过 10MB",
        "8. 法人证件类型/号码/地址：选填；运营商报备强依赖时再填",
        "9. 资质级别：选填，可填 P0、P1、P2；多个级别用顿号或逗号分隔。更新已有资质时请保留原行其他字段；已在签名资质级别管理中设置的签名以管理级别为准",
        "10. 支持图片的列：单位证件图片、责任人身份证正面/反面、法人身份证正面/反面、签名举证附件、引流号码举证附件、引流链接举证、商标唯一性举证、其他证明图片、经办人现场照片；图片文件建议小于 10MB，支持 PNG、JPEG 格式",
        "11. 同一「单位证件号码（为空按企业名）+ 短信签名 + 责任人 + 短信模板内容 + 引流号码1/2 + 短链/长链」视为同一条资质，重导入会整行覆盖并刷新入库时间；责任人或模板/引流不同的同签名记录会分别保留",
        "12. 导入备用资质库时，整批数据先完整留在备用库并生成导入批次，次日（T+1）系统自动将符合企业全称/规范简称的资质划入主库并在备用库保留划转痕迹",
    ]
    for i, note in enumerate(notes, 2):
        instructions.cell(row=i, column=1, value=note)

    output = io.BytesIO()
    wb.save(output)
    xlsx_bytes = output.getvalue()

    # Inject sample cell images into the template
    sample_img = Image.new("RGB", (120, 60), color=(220, 230, 241))
    draw = ImageDraw.Draw(sample_img)
    draw.text((10, 20), "示例\n请替换", fill=(50, 50, 50))
    img_buf = io.BytesIO()
    sample_img.save(img_buf, format="PNG")

    image_column = get_column_letter(_QUALIFICATION_HEADERS.index("签名举证附件") + 1)
    cell_images = {f"{image_column}2": img_buf.getvalue()}
    xlsx_bytes = inject_cell_images(xlsx_bytes, cell_images)

    return StreamingResponse(
        io.BytesIO(xlsx_bytes),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote('资质导入模板_v4.xlsx')}"
        },
    )


def _sync_diversion_short_link(obj: Any) -> None:
    """Keep the legacy link_address column and the explicit short-link column aligned."""
    short_link = getattr(obj, "diversion_short_link", None)
    legacy_link = getattr(obj, "link_address", None)
    fields_set = getattr(obj, "model_fields_set", set())
    if "diversion_short_link" in fields_set:
        obj.link_address = short_link
        return
    if "link_address" in fields_set:
        obj.diversion_short_link = legacy_link
        return
    if short_link and not legacy_link:
        obj.link_address = short_link
    elif legacy_link and not short_link:
        obj.diversion_short_link = legacy_link


def _qualification_identity_key(obj: QualificationInfo) -> tuple[str, ...]:
    """同一条资质的判定依据：证件号/企业名 + 签名 + 责任人 + 模板 + 引流信息。"""
    return qualification_signature_key(obj)


def _load_existing_qualifications(session: SessionDep, library: str = "primary") -> dict[tuple[str, ...], QualificationInfo]:
    existing = session.exec(select(QualificationInfo).where(
        QualificationInfo.library == library,
        QualificationInfo.archived == False,  # noqa: E712
    ).order_by(QualificationInfo.created_at.desc())).all()
    by_key: dict[tuple[str, ...], QualificationInfo] = {}
    for item in existing:
        by_key.setdefault(_qualification_identity_key(item), item)
    return by_key


def _format_local_datetime(dt: datetime | None) -> str:
    if not dt:
        return ""
    return dt.astimezone(get_timezone()).strftime("%Y-%m-%d %H:%M:%S")


def _analyze_qualification_import(
    *,
    session: SessionDep,
    content: bytes,
    library: Literal["primary", "backup"],
    require_enterprise_column: bool,
) -> dict[str, Any]:
    """解析 Excel、校验字段、按库判重，返回预览和正式导入共用的结构化分析结果。"""
    try:
        wb = load_workbook(io.BytesIO(content))
    except Exception:
        raise HTTPException(
            status_code=400, detail="无法解析 Excel 文件，请检查文件格式"
        )

    ws = wb.active
    rows = list(ws.iter_rows(values_only=True))
    if len(rows) < 1:
        raise HTTPException(status_code=400, detail="文件为空，请导入有效的 Excel 文件")

    header_row = [str(c).strip() if c is not None else "" for c in rows[0]]
    col_map: dict[str, int] = {}
    for col_idx, h in enumerate(header_row):
        norm = _normalize_header(h)
        if norm in _NORMALIZED_HEADER_TO_FIELD:
            col_map.setdefault(_NORMALIZED_HEADER_TO_FIELD[norm], col_idx)

    unrecognized_headers = [
        h
        for h in header_row
        if h
        and _normalize_header(h) not in _NORMALIZED_HEADER_TO_FIELD
        and _normalize_header(h) not in _NORMALIZED_IMAGE_HEADERS
        and h not in ("", "None")
    ]

    if require_enterprise_column and "enterprise_name" not in col_map:
        raise HTTPException(
            status_code=400,
            detail="模板不匹配：缺少必填列「企业名称」。请确认使用了正确的资质导入模板（首页 → 资质管理 → 下载模板）",
        )

    preview_rows: list[dict[str, str | None]] = []
    valid_objects: list[QualificationInfo] = []
    valid_row_indices: list[int] = []
    errors: list[dict[str, Any]] = []
    row_meta: dict[int, dict[str, Any]] = {}
    total_data_rows = 0
    unique_signatures: set[str] = set()

    for row_idx, row in enumerate(rows[1:], start=2):
        if all(c is None or str(c).strip() == "" for c in row):
            continue
        total_data_rows += 1

        def cell(col_name: str, row_values: tuple[Any, ...] = row) -> str | None:
            if col_name not in col_map:
                return None
            idx = col_map[col_name]
            if idx >= len(row_values):
                return None
            v = row_values[idx]
            if v is None or str(v).strip() == "":
                return None
            return str(v).strip()

        def parse_bool(col_name: str) -> bool | None:
            v = cell(col_name)
            if v is None:
                return None
            return v in ("是", "true", "True", "1", "TRUE")

        if len(preview_rows) < 5:
            preview_row: dict[str, str | None] = {}
            for field_name, col_idx in col_map.items():
                v = row[col_idx] if col_idx < len(row) else None
                preview_row[field_name] = (
                    str(v).strip() if v is not None and str(v).strip() else None
                )
            preview_rows.append(preview_row)

        enterprise_name = cell("enterprise_name")
        sms_signature = cell("sms_signature")
        responsible_name = cell("responsible_name")
        if sms_signature:
            unique_signatures.add(sms_signature)

        row_errors: list[dict[str, Any]] = []
        if not enterprise_name:
            row_errors.append(
                {
                    "row": row_idx,
                    "field": "企业名称",
                    "value": "",
                    "reason": "企业名称不能为空",
                    "suggestion": "请填写企业名称",
                }
            )

        levels_text = cell("qualification_levels")
        levels = (
            list(dict.fromkeys(re.split(r"[、,，\s]+", levels_text)))
            if levels_text
            else []
        )
        if any(level not in ("P0", "P1", "P2") for level in levels):
            row_errors.append(
                {
                    "row": row_idx,
                    "field": "资质级别",
                    "value": levels_text,
                    "reason": "资质级别无效",
                    "suggestion": "请填写 P0、P1、P2，多个级别用顿号或逗号分隔",
                }
            )
        for bool_field, cn_name in [
            ("signature_verified", "是否签名校验"),
            ("is_gateway_signature", "是否网关签名"),
            ("template_has_variable", "模板是否包含变量"),
            ("has_chatbot_registration", "是否包含Chatbot注册"),
        ]:
            v = cell(bool_field)
            if v and v not in (
                "是",
                "否",
                "true",
                "True",
                "1",
                "TRUE",
                "false",
                "False",
                "0",
                "FALSE",
            ):
                row_errors.append(
                    {
                        "row": row_idx,
                        "field": cn_name,
                        "value": v,
                        "reason": "布尔字段值无效",
                        "suggestion": "请填写「是」或「否」",
                    }
                )

        if row_errors:
            errors.extend(row_errors)
            row_meta[row_idx] = {
                "row": row_idx,
                "enterprise_name": enterprise_name or "",
                "sms_signature": sms_signature or "",
                "responsible_name": responsible_name or "",
                "action": "error",
                "reason": "；".join(e["reason"] for e in row_errors),
                "qualification_id": None,
            }
            continue

        obj = QualificationInfo(
            library=library,
            enterprise_name=enterprise_name,
            cert_type=cell("cert_type"),
            cert_number=cell("cert_number"),
            app_platform_name=cell("app_platform_name"),
            legal_representative_name=cell("legal_representative_name"),
            legal_representative_cert_type=cell("legal_representative_cert_type"),
            legal_representative_cert_number=cell("legal_representative_cert_number"),
            legal_representative_cert_address=cell("legal_representative_cert_address"),
            responsible_name=responsible_name,
            responsible_cert_type=cell("responsible_cert_type"),
            responsible_cert_number=cell("responsible_cert_number"),
            responsible_address=cell("responsible_address"),
            responsible_phone=cell("responsible_phone"),
            handler_name=cell("handler_name"),
            handler_cert_type=cell("handler_cert_type"),
            handler_cert_number=cell("handler_cert_number"),
            handler_address=cell("handler_address"),
            handler_phone=cell("handler_phone"),
            sms_signature=sms_signature,
            qualification_levels=levels,
            signature_type=cell("signature_type"),
            signature_verified=parse_bool("signature_verified"),
            is_gateway_signature=parse_bool("is_gateway_signature"),
            sms_template_content=cell("sms_template_content"),
            template_has_variable=parse_bool("template_has_variable"),
            template_param_type=cell("template_param_type"),
            template_param_length=cell("template_param_length"),
            business_attribute=cell("business_attribute"),
            business_type=cell("business_type"),
            business_subtype=cell("business_subtype"),
            specific_usage=cell("specific_usage"),
            diversion_number=cell("diversion_number"),
            diversion_number_2=cell("diversion_number_2"),
            diversion_number_type=cell("diversion_number_type"),
            diversion_number_usage=cell("diversion_number_usage"),
            diversion_content=cell("diversion_content"),
            link_address=cell("diversion_short_link"),
            diversion_short_link=cell("diversion_short_link"),
            diversion_long_link=cell("diversion_long_link"),
            link_type=cell("link_type"),
            has_chatbot_registration=parse_bool("has_chatbot_registration"),
            chatbot_description=cell("chatbot_description"),
            chatbot_category=cell("chatbot_category"),
        )
        valid_objects.append(obj)
        valid_row_indices.append(row_idx)

    existing_map = _load_existing_qualifications(session, library) if valid_objects else {}
    seen_keys: dict[tuple[str, ...], int] = {}
    to_insert: list[tuple[QualificationInfo, int]] = []
    to_update: list[tuple[QualificationInfo, QualificationInfo, int]] = []
    skipped_rows: list[int] = []

    for obj, row_idx in zip(valid_objects, valid_row_indices, strict=True):
        key = _qualification_identity_key(obj)
        if key in seen_keys:
            first_row = seen_keys[key]
            skipped_rows.append(row_idx)
            row_meta[row_idx] = {
                "row": row_idx,
                "enterprise_name": obj.enterprise_name or "",
                "sms_signature": obj.sms_signature or "",
                "responsible_name": obj.responsible_name or "",
                "action": "skip",
                "reason": f"与文件第 {first_row} 行重复，跳过",
                "qualification_id": None,
            }
            continue
        seen_keys[key] = row_idx
        existing = existing_map.get(key)
        if existing is not None:
            to_update.append((existing, obj, row_idx))
            row_meta[row_idx] = {
                "row": row_idx,
                "enterprise_name": obj.enterprise_name or "",
                "sms_signature": obj.sms_signature or "",
                "responsible_name": obj.responsible_name or "",
                "action": "update",
                "reason": f"匹配库内已有记录（原入库时间 {_format_local_datetime(existing.created_at)}），整行覆盖",
                "qualification_id": str(existing.id),
            }
            continue
        to_insert.append((obj, row_idx))
        if library == "backup":
            reason = (
                "新增入备用库（符合规范，次日自动划入主库）"
                if auto_compliance_reason(obj.sms_signature, obj.enterprise_name, obj.signature_type)
                else "新增入备用库（待人工核验）"
            )
        else:
            reason = "新增记录"
        row_meta[row_idx] = {
            "row": row_idx,
            "enterprise_name": obj.enterprise_name or "",
            "sms_signature": obj.sms_signature or "",
            "responsible_name": obj.responsible_name or "",
            "action": "insert",
            "reason": reason,
            "qualification_id": None,
        }

    ordered_row_results = [row_meta[r] for r in sorted(row_meta)]
    error_row_count = len({e["row"] for e in errors})
    summary = {
        "total_rows": total_data_rows,
        "will_insert_count": len(to_insert),
        "will_update_count": len(to_update),
        "will_skip_count": len(skipped_rows),
        "error_count": error_row_count,
        "unique_signature_count": len(unique_signatures),
    }
    return {
        "header_row": header_row,
        "unrecognized_headers": unrecognized_headers,
        "preview_rows": preview_rows,
        "total_data_rows": total_data_rows,
        "to_insert": to_insert,
        "to_update": to_update,
        "skipped_rows": skipped_rows,
        "errors": errors,
        "row_results": ordered_row_results,
        "summary": summary,
    }


@router.post("/import/preview", dependencies=[import_perm])
def preview_qualifications_import(
    *,
    session: SessionDep,
    file: UploadFile = File(...),
    library: Literal["primary", "backup"] = Form("primary"),
) -> Any:
    """解析 Excel 并预检每行去向（新增/覆盖/跳过/错误），供导入前核对。"""
    if not file.filename or not file.filename.endswith((".xlsx", ".xls")):
        raise HTTPException(status_code=400, detail="仅支持 .xlsx 或 .xls 文件")
    content = file.file.read()
    analysis = _analyze_qualification_import(
        session=session,
        content=content,
        library=library,
        require_enterprise_column=False,
    )
    return {
        "headers": analysis["header_row"],
        "rows": analysis["preview_rows"],
        "unrecognized_headers": analysis["unrecognized_headers"],
        "total_data_rows": analysis["total_data_rows"],
        "summary": analysis["summary"],
        "row_results": analysis["row_results"],
    }


@router.post("/import", dependencies=[import_perm])
def import_qualifications(
    *,
    session: SessionDep,
    current_user: CurrentUser,
    request: Request,
    file: UploadFile = File(...),
    library: Literal["primary", "backup"] = Form("primary"),
) -> Any:
    if not file.filename or not file.filename.endswith((".xlsx", ".xls")):
        raise HTTPException(status_code=400, detail="仅支持 .xlsx 或 .xls 文件")

    content = file.file.read()
    analysis = _analyze_qualification_import(
        session=session,
        content=content,
        library=library,
        require_enterprise_column=True,
    )
    header_row: list[str] = analysis["header_row"]
    unrecognized_headers: list[str] = analysis["unrecognized_headers"]
    to_insert: list[tuple[QualificationInfo, int]] = analysis["to_insert"]
    to_update: list[tuple[QualificationInfo, QualificationInfo, int]] = analysis["to_update"]
    skipped_rows: list[int] = analysis["skipped_rows"]
    errors: list[dict[str, Any]] = analysis["errors"]
    row_results: list[dict[str, Any]] = analysis["row_results"]

    action_done_map = {
        "insert": "inserted",
        "update": "updated",
        "skip": "skipped",
        "error": "error",
    }
    for item in row_results:
        item["action"] = action_done_map.get(item["action"], item["action"])

    if not to_insert and not to_update and (errors or skipped_rows):
        return {
            "total": len({e["row"] for e in errors}) + len(skipped_rows),
            "success_count": 0,
            "updated_count": 0,
            "auto_promoted_count": 0,
            "error_count": len(errors),
            "errors": errors,
            "skipped_count": len(skipped_rows),
            "skipped_rows": skipped_rows,
            "unrecognized_headers": unrecognized_headers,
            "row_results": row_results,
        }

    if not to_insert and not to_update:
        raise HTTPException(status_code=400, detail="文件中没有有效数据")

    imported_at = utcnow()
    batch: BackupImportBatch | None = None
    if library == "backup":
        local_now = imported_at.astimezone(get_timezone())
        batch = BackupImportBatch(
            batch_no=f"BK{local_now.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:4].upper()}",
            filename=file.filename or "",
            imported_by_id=current_user.id,
            imported_by_name=current_user.full_name or current_user.email,
            imported_at=imported_at,
            scheduled_promote_at=next_day_midnight_utc(imported_at),
            status="pending",
            total_count=len(to_insert) + len(to_update) + len(skipped_rows),
            new_count=len(to_insert),
            updated_count=len(to_update),
            skipped_count=len(skipped_rows),
            promoted_count=0,
            remained_count=len(to_insert) + len(to_update),
        )
        session.add(batch)
        session.flush()

    series_rules = list(session.exec(select(SignatureSeriesRule)).all())
    objects: list[QualificationInfo] = []
    data_row_indices: list[int] = []
    inserted_by_row: dict[int, QualificationInfo] = {}

    for existing, obj, row_idx in to_update:
        kept_levels = existing.qualification_levels
        for field_name in QualificationInfoBase.model_fields:
            if field_name not in ("library", "signature_series", "signature_series_names"):
                setattr(existing, field_name, getattr(obj, field_name))
        if not obj.qualification_levels:
            existing.qualification_levels = kept_levels
        apply_managed_signature_levels(session, existing)
        existing.created_at = imported_at
        existing.updated_at = imported_at
        existing.import_row_no = row_idx
        existing.imported_by_id = current_user.id
        existing.imported_by_name = current_user.username
        if batch is not None:
            existing.source_batch_id = batch.id
        session.add(existing)

    for obj, row_idx in to_insert:
        obj.import_row_no = row_idx
        obj.imported_by_id = current_user.id
        obj.imported_by_name = current_user.username
        obj.created_at = imported_at
        obj.updated_at = imported_at
        obj.signature_series_names = matching_series_names(session, obj.sms_signature, series_rules)
        obj.signature_series = obj.signature_series_names[0] if obj.signature_series_names else None
        apply_managed_signature_levels(session, obj)
        if batch is not None:
            obj.source_batch_id = batch.id
        objects.append(obj)
        data_row_indices.append(row_idx)
        inserted_by_row[row_idx] = obj

    session.add_all(objects)
    session.flush()

    for item in row_results:
        if item["action"] == "inserted" and item["row"] in inserted_by_row:
            item["qualification_id"] = str(inserted_by_row[item["row"]].id)

    warnings: list[str] = []
    if objects and file.filename.endswith(".xlsx"):
        all_images: list = []
        try:
            all_images.extend(
                extract_cell_images_from_xlsx(
                    content,
                    headers=header_row,
                    data_row_indices=data_row_indices,
                )
            )
        except Exception as e:
            warnings.append(f"单元格图片提取失败: {e}")
        try:
            all_images.extend(
                extract_images_from_xlsx(
                    content,
                    headers=header_row,
                    data_row_indices=data_row_indices,
                )
            )
        except Exception as e:
            warnings.append(f"浮动图片提取失败: {e}")
        if all_images:
            _, img_warnings, img_errors = upload_import_images(
                images=all_images,
                objects=objects,
                entity_type="qualification_info",
                session=session,
            )
            warnings.extend(img_warnings)
            errors.extend(img_errors)

    session.commit()
    log_operation(
        session=session, user=current_user,
        user_ip=request.client.host if request.client else "",
        module="qualifications", action="import",
        target=file.filename or "资质导入",
        detail=f"新增 {len(objects)} 条，更新 {len(to_update)} 条",
    )

    response_payload: dict[str, Any] = {
        "total": len(objects) + len(to_update) + len(skipped_rows) + len({e["row"] for e in errors}),
        "success_count": len(objects),
        "updated_count": len(to_update),
        "auto_promoted_count": 0,
        "error_count": len(errors),
        "errors": errors,
        "skipped_count": len(skipped_rows),
        "skipped_rows": skipped_rows,
        "warnings": warnings,
        "unrecognized_headers": unrecognized_headers,
        "row_results": row_results,
    }
    if batch is not None:
        response_payload["batch_id"] = str(batch.id)
        response_payload["batch_no"] = batch.batch_no
        response_payload["message"] = (
            f"导入完成（批次 {batch.batch_no}）：新增 {len(objects)} 条，更新 {len(to_update)} 条，"
            f"跳过 {len(skipped_rows)} 条；全部已入备用库，符合规范的将于次日自动划入主库"
        )
    return response_payload


class ImportErrorReport(BaseModel):
    errors: list[dict]


class ImportReconcileReport(BaseModel):
    rows: list[dict[str, Any]]


class QualificationBatchDelete(BaseModel):
    ids: list[uuid.UUID]


class QualificationBatchLevels(BaseModel):
    ids: list[uuid.UUID]
    levels: list[Literal["P0", "P1", "P2"]]


class SignatureLevelsUpdate(BaseModel):
    signature: str
    levels: list[Literal["P0", "P1", "P2"]]


class SignatureLevelsBatchRow(BaseModel):
    row_number: int | None = None
    signature: str
    levels: str


class SignatureLevelsBatch(BaseModel):
    rows: list[SignatureLevelsBatchRow]


class SignatureBatchClassify(BaseModel):
    signatures: list[str]
    library: Literal["primary", "backup"] = "primary"
    series_name: str | None = None


class SignatureSeriesRuleBatch(BaseModel):
    series_name: str
    patterns: list[str]


class BackupCleanupRequest(BaseModel):
    before: date | None = None
    reported: bool | None = None
    dry_run: bool = True
    ids: list[uuid.UUID] | None = None


class BackupPromotionRequest(BaseModel):
    dry_run: bool = True
    ids: list[uuid.UUID] | None = None


class BackupManualPromotionRequest(BaseModel):
    ids: list[uuid.UUID]


@router.post("/import/error-report", dependencies=[import_perm])
def download_import_error_report(body: ImportErrorReport) -> Any:
    """Generate an Excel file highlighting import errors."""
    from openpyxl.styles import Font, PatternFill

    wb = Workbook()
    ws = wb.active
    ws.title = "导入错误报告"

    headers = ["行号", "字段", "原值", "失败原因", "修复建议"]
    for col, h in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col, value=h)
        cell.font = Font(bold=True)

    red_fill = PatternFill(start_color="FFD7D7", end_color="FFD7D7", fill_type="solid")
    for i, err in enumerate(body.errors, 2):
        ws.cell(row=i, column=1, value=err.get("row"))
        ws.cell(row=i, column=2, value=err.get("field"))
        ws.cell(row=i, column=3, value=err.get("value"))
        ws.cell(row=i, column=4, value=err.get("reason"))
        ws.cell(row=i, column=5, value=err.get("suggestion"))
        for col in range(1, 6):
            ws.cell(row=i, column=col).fill = red_fill

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)
    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote('导入错误报告.xlsx')}"
        },
    )


@router.post("/import/reconcile-report", dependencies=[import_perm])
def download_import_reconcile_report(body: ImportReconcileReport) -> Any:
    """导出导入逐行核对明细表，方便与源表格逐条对齐。"""
    from openpyxl.styles import Font

    wb = Workbook()
    ws = wb.active
    ws.title = "导入核对明细"

    headers = ["源表行号", "企业名称", "短信签名", "责任人", "处理结果", "说明"]
    for col, h in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col, value=h)
        cell.font = Font(bold=True)

    action_labels = {
        "insert": "预计新增",
        "inserted": "已新增",
        "update": "预计覆盖",
        "updated": "已覆盖",
        "skip": "预计跳过",
        "skipped": "重复跳过",
        "error": "校验失败",
    }
    for i, item in enumerate(body.rows, 2):
        ws.cell(row=i, column=1, value=item.get("row"))
        ws.cell(row=i, column=2, value=item.get("enterprise_name", ""))
        ws.cell(row=i, column=3, value=item.get("sms_signature", ""))
        ws.cell(row=i, column=4, value=item.get("responsible_name", ""))
        ws.cell(row=i, column=5, value=action_labels.get(item.get("action", ""), item.get("action", "")))
        ws.cell(row=i, column=6, value=item.get("reason", ""))

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)
    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote('导入核对明细表.xlsx')}"
        },
    )


@router.post("/batch-by-signatures", dependencies=[write_perm], response_model=BatchSignatureResponse)
def batch_by_signatures(*, session: SessionDep, body: BatchSignatureRequest) -> Any:
    imported_start = None
    imported_end = None
    if body.import_precision is not None:
        if not body.import_start or not body.import_end:
            raise HTTPException(status_code=400, detail="请选择完整的导入时间范围")
        try:
            if body.import_precision == "month":
                start = datetime.strptime(body.import_start, "%Y-%m")
                end = datetime.strptime(body.import_end, "%Y-%m")
                end = end.replace(year=end.year + 1, month=1) if end.month == 12 else end.replace(month=end.month + 1)
            elif body.import_precision == "day":
                start = datetime.strptime(body.import_start, "%Y-%m-%d")
                end = datetime.strptime(body.import_end, "%Y-%m-%d") + timedelta(days=1)
            else:
                start = datetime.fromisoformat(body.import_start)
                end = datetime.fromisoformat(body.import_end).replace(microsecond=0) + timedelta(seconds=1)
        except ValueError:
            raise HTTPException(status_code=400, detail="导入时间格式无效")
        local_tz = get_timezone()
        imported_start = start.replace(tzinfo=start.tzinfo or local_tz).astimezone(timezone.utc)
        imported_end = end.replace(tzinfo=end.tzinfo or local_tz).astimezone(timezone.utc)
        if imported_start >= imported_end:
            raise HTTPException(status_code=400, detail="开始时间不能晚于结束时间")
    elif body.import_datetime is not None:
        local_tz = get_timezone()
        local_start = body.import_datetime.replace(microsecond=0)
        if local_start.tzinfo is None:
            local_start = local_start.replace(tzinfo=local_tz)
        imported_start = local_start.astimezone(timezone.utc)
        imported_end = imported_start + timedelta(seconds=1)
    elif body.import_date is not None:
        local_tz = get_timezone()
        local_start = datetime.combine(body.import_date, time.min, tzinfo=local_tz)
        local_end = local_start + timedelta(days=1)
        imported_start = local_start.astimezone(timezone.utc)
        imported_end = local_end.astimezone(timezone.utc)

    qualified, unmatched = get_qualifications_by_signatures(
        session=session,
        signatures=body.signatures,
        imported_start=imported_start,
        imported_end=imported_end,
        library=body.library,
        business_type=body.business_type,
        business_attribute=body.business_attribute,
    )
    return BatchSignatureResponse(
        matched_qualifications=qualified,
        unmatched_signatures=unmatched,
    )


@router.get("/importers", dependencies=[read_perm])
def list_qualification_importers(session: SessionDep) -> list[dict[str, str]]:
    rows = session.exec(
        select(QualificationInfo.imported_by_id, QualificationInfo.imported_by_name)
        .where(
            QualificationInfo.imported_by_id.is_not(None),
            QualificationInfo.archived == False,  # noqa: E712
        )
        .distinct()
        .order_by(QualificationInfo.imported_by_name)
    ).all()
    return [{"id": str(user_id), "name": name or str(user_id)} for user_id, name in rows]


@router.get("/ids-by-importer", dependencies=[read_perm])
def list_qualification_ids_by_importer(
    session: SessionDep, imported_by_id: uuid.UUID, library: Literal["primary", "backup"] = "primary",
) -> list[uuid.UUID]:
    return list(session.exec(select(QualificationInfo.id).where(
        QualificationInfo.imported_by_id == imported_by_id,
        QualificationInfo.library == library,
        QualificationInfo.archived == False,  # noqa: E712
    )).all())


@router.get("", dependencies=[read_perm], response_model=QualificationInfosPublic)
@router.get("/", dependencies=[read_perm], include_in_schema=False, response_model=QualificationInfosPublic)
def read_qualifications(
    session: SessionDep,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    enterprise_name: str | None = None,
    cert_number: str | None = None,
    identity_cert_number: str | None = None,
    sms_signature: str | None = None,
    sms_signature_mode: Literal["contains", "exact"] = "contains",
    diversion_info: str | None = None,
    library: Literal["primary", "backup"] = "primary",
    backup_status: Literal["all", "pending", "promoted"] = "all",
    source_batch_id: uuid.UUID | None = None,
    imported_by_id: uuid.UUID | None = None,
    signature_series: str | None = None,
    qualification_level: Literal["P0", "P1", "P2"] | None = None,
    business_type: str | None = None,
    business_attribute: str | None = None,
) -> Any:
    skip = (page - 1) * page_size
    items, total = list_qualifications(
        session=session,
        skip=skip,
        limit=page_size,
        enterprise_name=enterprise_name,
        cert_number=cert_number,
        identity_cert_number=identity_cert_number,
        sms_signature=sms_signature,
        sms_signature_mode=sms_signature_mode,
        diversion_info=diversion_info,
        library=library,
        backup_status=backup_status,
        source_batch_id=source_batch_id,
        imported_by_id=imported_by_id,
        signature_series=signature_series,
        qualification_level=qualification_level,
        business_type=business_type,
        business_attribute=business_attribute,
    )
    return QualificationInfosPublic(
        data=items, total=total, page=page, page_size=page_size
    )


@router.get("/series-rules", dependencies=[read_perm], response_model=list[SignatureSeriesRule])
def list_series_rules(session: SessionDep) -> Any:
    return session.exec(select(SignatureSeriesRule).order_by(SignatureSeriesRule.pattern)).all()


@router.post("/series-rules/classify-signatures", dependencies=[write_perm])
def classify_imported_signatures(session: SessionDep, body: SignatureBatchClassify) -> Any:
    signatures = list(dict.fromkeys(value.strip() for value in body.signatures if value.strip()))
    if not signatures:
        raise HTTPException(status_code=400, detail="请导入签名")
    selected_series = body.series_name.strip() if body.series_name else None
    series_rules = list(session.exec(select(SignatureSeriesRule)).all())
    if selected_series and selected_series not in {rule.series_name for rule in series_rules}:
        raise HTTPException(status_code=400, detail="请选择已有签名系列")
    items = session.exec(select(QualificationInfo).where(
        sql_col(QualificationInfo.sms_signature).in_(signatures),
        QualificationInfo.library == body.library,
        QualificationInfo.archived == False,  # noqa: E712
    )).all()
    matched = set()
    for item in items:
        names = [selected_series] if selected_series else matching_series_names(session, item.sms_signature, series_rules)
        item.signature_series_names = names
        item.signature_series = names[0] if names else None
        session.add(item)
        if item.sms_signature:
            matched.add(item.sms_signature)
    session.commit()
    return {"updated_count": len(items), "unmatched_signatures": [value for value in signatures if value not in matched]}


@router.post("/series-rules/batch", dependencies=[write_perm], response_model=list[SignatureSeriesRule])
def create_series_rules_batch(session: SessionDep, body: SignatureSeriesRuleBatch) -> Any:
    name = body.series_name.strip()
    patterns = list(dict.fromkeys(value.strip() for value in body.patterns if value.strip()))
    if not name or len(name) > 100 or not patterns or any(len(value) > 200 for value in patterns):
        raise HTTPException(status_code=400, detail="系列名称或匹配词无效")
    existing = session.exec(select(SignatureSeriesRule).where(sql_col(SignatureSeriesRule.pattern).in_(patterns))).first()
    if existing:
        raise HTTPException(status_code=409, detail=f"匹配词已存在：{existing.pattern}")
    rules = [SignatureSeriesRule(pattern=pattern, series_name=name) for pattern in patterns]
    session.add_all(rules)
    try:
        session.flush()
        reclassify_qualifications(session)
        session.commit()
    except Exception:
        session.rollback()
        raise
    return rules


@router.patch("/batch-levels", dependencies=[write_perm])
def batch_set_qualification_levels(session: SessionDep, body: QualificationBatchLevels) -> Any:
    if not body.ids:
        raise HTTPException(status_code=400, detail="请选择资质")
    levels: list[str] = list(dict.fromkeys(body.levels))
    items = session.exec(select(QualificationInfo).where(
        sql_col(QualificationInfo.id).in_(body.ids),
        QualificationInfo.archived == False,  # noqa: E712
    )).all()
    if any(session.get(GlobalSignatureLevel, (item.sms_signature or "").strip()) for item in items):
        raise HTTPException(status_code=409, detail="已按签名管理的级别请在管理签名资质级别中修改")
    for item in items:
        item.qualification_levels = levels
        session.add(item)
    session.commit()
    return {"updated_count": len(items)}


@router.post("/series-rules", dependencies=[write_perm], response_model=SignatureSeriesRule)
def create_series_rule(session: SessionDep, body: SignatureSeriesRuleInput) -> Any:
    pattern, name = body.pattern.strip(), body.series_name.strip()
    if not pattern or not name:
        raise HTTPException(status_code=400, detail="匹配词和系列名称不能为空")
    if session.exec(select(SignatureSeriesRule).where(SignatureSeriesRule.pattern == pattern)).first():
        raise HTTPException(status_code=409, detail="匹配词已存在")
    rule = SignatureSeriesRule(pattern=pattern, series_name=name)
    session.add(rule)
    try:
        session.flush()
        reclassify_qualifications(session)
        session.commit()
    except Exception:
        session.rollback()
        raise
    session.refresh(rule)
    return rule


@router.post("/backup-cleanup", dependencies=[write_perm])
def archive_backup_qualifications(session: SessionDep, body: BackupCleanupRequest) -> Any:
    if body.before is None and body.reported is None:
        raise HTTPException(status_code=400, detail="至少选择入库时间或报备状态")
    if not body.dry_run and not body.ids:
        raise HTTPException(status_code=400, detail="请先预览并确认要归档的记录")
    query = select(QualificationInfo).where(
        QualificationInfo.library == "backup",
        QualificationInfo.archived == False,  # noqa: E712
    )
    if body.before is not None:
        cutoff = datetime.combine(body.before, time.min, tzinfo=get_timezone()).astimezone(timezone.utc)
        query = query.where(QualificationInfo.created_at < cutoff)
    candidates = session.exec(query).all()
    reported_ids = {
        qualification_id
        for task in session.exec(select(FilingTask)).all()
        for qualification_id in task.qualification_ids
    }
    selected = [item for item in candidates if
                (body.reported is None or (str(item.id) in reported_ids) == body.reported)
                and (body.dry_run or item.id in body.ids)]
    if not body.dry_run:
        for item in selected:
            item.archived = True
            session.add(item)
        session.commit()
    return {"count": len(selected), "ids": [str(item.id) for item in selected], "dry_run": body.dry_run}


@router.post("/backup-promote", dependencies=[write_perm])
def promote_backup_qualifications(
    session: SessionDep, body: BackupPromotionRequest, current_user: CurrentUser, request: Request
) -> Any:
    if not body.dry_run and not body.ids:
        raise HTTPException(status_code=400, detail="请先预览并确认要划入的记录")
    query = select(QualificationInfo).where(
        QualificationInfo.library == "backup",
        QualificationInfo.archived == False,  # noqa: E712
    )
    if not body.dry_run:
        query = query.where(sql_col(QualificationInfo.id).in_(body.ids))
    primary_keys = set(_load_existing_qualifications(session, "primary"))
    selected: list[QualificationInfo] = []
    for item in session.exec(query.order_by(QualificationInfo.created_at.desc())).all():
        key = _qualification_identity_key(item)
        if auto_compliance_reason(item.sms_signature, item.enterprise_name, item.signature_type) and key not in primary_keys:
            selected.append(item)
            primary_keys.add(key)
    if not body.dry_run:
        now = utcnow()
        touched_batches: set[uuid.UUID] = set()
        for item in selected:
            reason = auto_compliance_reason(item.sms_signature, item.enterprise_name, item.signature_type) or "合规自动划入"
            item.library = "primary"
            item.promoted_from_library = "backup"
            item.promoted_at = now
            item.promotion_note = format_promotion_note(now, "auto")
            item.updated_at = now
            session.add(item)
            if item.source_batch_id:
                touched_batches.add(item.source_batch_id)
            session.add(
                BackupPromotionLog(
                    batch_id=item.source_batch_id,
                    qualification_id=item.id,
                    enterprise_name=item.enterprise_name,
                    sms_signature=item.sms_signature,
                    import_row_no=item.import_row_no,
                    outcome="promoted",
                    reason=reason,
                    trigger_type="manual_auto",
                    promoted_at=now,
                )
            )
        session.flush()
        sync_batch_counts(session, touched_batches)
        if selected:
            log_operation(
                session=session, user=current_user,
                user_ip=request.client.host if request.client else "",
                module="qualifications", action="auto_promote",
                target=f"{len(selected)} 条备用资质",
            )
        session.commit()
    return {"count": len(selected), "ids": [str(item.id) for item in selected], "dry_run": body.dry_run}


@router.post("/backup-promote/manual", dependencies=[write_perm])
def manually_promote_backup_qualifications(
    session: SessionDep, body: BackupManualPromotionRequest, current_user: CurrentUser, request: Request
) -> Any:
    if not body.ids:
        raise HTTPException(status_code=400, detail="请选择备用资质")
    items = session.exec(select(QualificationInfo).where(
        sql_col(QualificationInfo.id).in_(body.ids),
        QualificationInfo.library == "backup",
        QualificationInfo.archived == False,  # noqa: E712
    )).all()
    if len(items) != len(set(body.ids)):
        raise HTTPException(status_code=400, detail="所选资质包含无效记录")
    primary_keys = set(_load_existing_qualifications(session, "primary"))
    item_keys = [_qualification_identity_key(item) for item in items]
    if any(key in primary_keys for key in item_keys) or len(item_keys) != len(set(item_keys)):
        raise HTTPException(status_code=409, detail="主库已有相同资质")
    now = utcnow()
    touched_batches: set[uuid.UUID] = set()
    for item in items:
        item.library = "primary"
        item.promoted_from_library = "backup"
        item.promoted_at = now
        item.promotion_note = format_promotion_note(now, "manual")
        item.updated_at = now
        session.add(item)
        if item.source_batch_id:
            touched_batches.add(item.source_batch_id)
        session.add(
            BackupPromotionLog(
                batch_id=item.source_batch_id,
                qualification_id=item.id,
                enterprise_name=item.enterprise_name,
                sms_signature=item.sms_signature,
                import_row_no=item.import_row_no,
                outcome="promoted",
                reason="人工确认划入",
                trigger_type="manual",
                promoted_at=now,
            )
        )
    session.flush()
    sync_batch_counts(session, touched_batches)
    log_operation(
        session=session, user=current_user,
        user_ip=request.client.host if request.client else "",
        module="qualifications", action="manual_promote",
        target=f"{len(items)} 条备用资质",
    )
    session.commit()
    return {"count": len(items), "ids": [str(item.id) for item in items]}


def _build_batch_detail_items(
    session: SessionDep, batch: BackupImportBatch
) -> list[BackupPromotionItemPublic]:
    quals = list(
        session.exec(
            select(QualificationInfo)
            .where(
                QualificationInfo.source_batch_id == batch.id,
                QualificationInfo.archived == False,  # noqa: E712
            )
            .order_by(QualificationInfo.import_row_no.asc(), QualificationInfo.created_at.asc())
        ).all()
    )
    logs = list(
        session.exec(
            select(BackupPromotionLog)
            .where(BackupPromotionLog.batch_id == batch.id)
            .order_by(BackupPromotionLog.promoted_at.desc())
        ).all()
    )
    latest_log_by_qual: dict[uuid.UUID, BackupPromotionLog] = {}
    for entry in logs:
        latest_log_by_qual.setdefault(entry.qualification_id, entry)

    items: list[BackupPromotionItemPublic] = []
    for qual in quals:
        log = latest_log_by_qual.get(qual.id)
        if qual.library == "primary":
            outcome = "promoted"
            reason = log.reason if log else (qual.promotion_note or "已划入主库")
        elif batch.status == "completed":
            outcome = "remained"
            reason = (
                log.reason
                if log
                else compliance_failure_reason(
                    qual.sms_signature, qual.enterprise_name, qual.signature_type
                )
            )
        else:
            outcome = "pending"
            comp = auto_compliance_reason(qual.sms_signature, qual.enterprise_name, qual.signature_type)
            reason = f"符合{comp}，等待次日自动划入" if comp else compliance_failure_reason(
                qual.sms_signature, qual.enterprise_name, qual.signature_type
            )
        items.append(
            BackupPromotionItemPublic(
                qualification_id=qual.id,
                import_row_no=qual.import_row_no,
                enterprise_name=qual.enterprise_name,
                sms_signature=qual.sms_signature,
                responsible_name=qual.responsible_name,
                library=qual.library,
                outcome=outcome,
                reason=reason,
                promoted_at=qual.promoted_at or (log.promoted_at if log else None),
                promotion_note=qual.promotion_note,
            )
        )
    return items


@router.get("/backup-batches", dependencies=[read_perm], response_model=BackupImportBatchesPublic)
def list_backup_import_batches(
    session: SessionDep,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
) -> Any:
    total = session.exec(select(func.count()).select_from(BackupImportBatch)).one()
    batches = list(
        session.exec(
            select(BackupImportBatch)
            .order_by(BackupImportBatch.imported_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    return BackupImportBatchesPublic(
        data=[BackupImportBatchPublic.model_validate(b) for b in batches],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("/backup-batches/run-due", dependencies=[write_perm])
def trigger_due_backup_promotions(session: SessionDep) -> Any:
    """手动触发一次到期（T+1）备用库自动划转检查。"""
    return run_due_backup_promotions(session)


@router.get("/backup-batches/{batch_id}", dependencies=[read_perm], response_model=BackupImportBatchDetail)
def get_backup_import_batch_detail(session: SessionDep, batch_id: uuid.UUID) -> Any:
    batch = session.get(BackupImportBatch, batch_id)
    if not batch:
        raise HTTPException(status_code=404, detail="导入批次不存在")
    items = _build_batch_detail_items(session, batch)
    return BackupImportBatchDetail(
        batch=BackupImportBatchPublic.model_validate(batch),
        items=items,
    )


@router.get("/backup-batches/{batch_id}/export", dependencies=[read_perm])
def export_backup_import_batch_detail(session: SessionDep, batch_id: uuid.UUID) -> Any:
    from openpyxl.styles import Font

    batch = session.get(BackupImportBatch, batch_id)
    if not batch:
        raise HTTPException(status_code=404, detail="导入批次不存在")
    items = _build_batch_detail_items(session, batch)

    wb = Workbook()
    ws = wb.active
    ws.title = "划转明细"
    headers = ["源表行号", "企业名称", "短信签名", "责任人", "当前去向", "原因/说明", "划转时间"]
    for col, h in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col, value=h)
        cell.font = Font(bold=True)

    outcome_labels = {
        "promoted": "已划入主库",
        "remained": "留在备用库",
        "pending": "待次日划转",
    }
    for i, item in enumerate(items, 2):
        ws.cell(row=i, column=1, value=item.import_row_no)
        ws.cell(row=i, column=2, value=item.enterprise_name)
        ws.cell(row=i, column=3, value=item.sms_signature or "")
        ws.cell(row=i, column=4, value=item.responsible_name or "")
        ws.cell(row=i, column=5, value=outcome_labels.get(item.outcome, item.outcome))
        ws.cell(row=i, column=6, value=item.promotion_note or item.reason)
        ws.cell(row=i, column=7, value=_format_local_datetime(item.promoted_at))

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)
    filename = f"备用库划转明细_{batch.batch_no}.xlsx"
    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"
        },
    )


@router.patch("/series-rules/{rule_id}", dependencies=[write_perm], response_model=SignatureSeriesRule)
def update_series_rule(session: SessionDep, rule_id: uuid.UUID, body: SignatureSeriesRuleInput) -> Any:
    rule = session.get(SignatureSeriesRule, rule_id)
    if not rule:
        raise HTTPException(status_code=404, detail="系列规则不存在")
    pattern, name = body.pattern.strip(), body.series_name.strip()
    if not pattern or not name:
        raise HTTPException(status_code=400, detail="匹配词和系列名称不能为空")
    conflict = session.exec(select(SignatureSeriesRule).where(SignatureSeriesRule.pattern == pattern)).first()
    if conflict and conflict.id != rule_id:
        raise HTTPException(status_code=409, detail="匹配词已存在")
    rule.pattern, rule.series_name = pattern, name
    session.add(rule)
    try:
        session.flush()
        reclassify_qualifications(session)
        session.commit()
    except Exception:
        session.rollback()
        raise
    session.refresh(rule)
    return rule


@router.delete("/series-rules/{rule_id}", dependencies=[write_perm])
def delete_series_rule(session: SessionDep, rule_id: uuid.UUID) -> Any:
    rule = session.get(SignatureSeriesRule, rule_id)
    if not rule:
        raise HTTPException(status_code=404, detail="系列规则不存在")
    session.delete(rule)
    try:
        session.flush()
        reclassify_qualifications(session)
        session.commit()
    except Exception:
        session.rollback()
        raise
    return {"message": "系列规则已删除"}


@router.post("", dependencies=[write_perm], response_model=QualificationInfoPublic)
@router.post("/", dependencies=[write_perm], include_in_schema=False, response_model=QualificationInfoPublic)
def create_qualification_endpoint(
    *,
    session: SessionDep,
    create: QualificationInfoCreate,
    current_user: CurrentUser,
    request: Request,
) -> Any:
    if create.library not in ("primary", "backup"):
        raise HTTPException(status_code=400, detail="资质库无效")
    _sync_diversion_short_link(create)
    result = create_qualification(session=session, create=create, imported_by_id=current_user.id, imported_by_name=current_user.username)
    log_operation(
        session=session,
        user=current_user,
        user_ip=request.client.host if request.client else "",
        module="qualifications",
        action="create",
        target=result.enterprise_name or str(result.id),
    )
    return result


@router.get("/delete-template", dependencies=[import_perm])
def download_qualification_delete_template() -> Any:
    from openpyxl.styles import Font

    wb = Workbook()
    ws = wb.active
    ws.title = "批量删除清单"
    ws.append(list(_DELETE_HEADERS))
    ws.append(["示例签名", "2026-01-01 10:30:25", ""])
    ws.append(["示例签名", "2026-01-01", "2026-03-31"])

    notes = wb.create_sheet("填写说明")
    notes.cell(row=1, column=1, value="资质批量删除说明").font = Font(bold=True, size=14)
    for i, note in enumerate([
        "1. 短信签名：必填，需与资质中的签名完全一致",
        "2. 开始时间：必填，资质的导入时间。可只填日期（2026-01-01）或精确到秒（2026-01-01 10:30:25）",
        "3. 结束时间：选填。留空表示匹配开始时间当天（只填日期）或该秒（填到时分秒）；填写后匹配时间段，结束日只填日期时含当天",
        "4. 上传后先预览匹配结果，确认后才会删除；删除为归档，不影响历史报备文件",
        "5. 精确到秒的时间前后各放宽 2 秒容错，上传与入库的秒级延迟不会误判为「时间不符」；建议按批次多行一起填写，区间重叠的记录只删一次",
    ], 2):
        notes.cell(row=i, column=1, value=note)

    output = io.BytesIO()
    wb.save(output)
    return StreamingResponse(
        io.BytesIO(output.getvalue()),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote('资质批量删除模板.xlsx')}"},
    )


@router.get("/signature-levels", dependencies=[read_perm])
def list_signature_levels(
    session: SessionDep,
    search: str = "",
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
) -> Any:
    signature_expr = func.trim(QualificationInfo.sms_signature)
    query: Any = select(
        signature_expr.label("signature"),
        func.count().label("qualification_count"),
    ).where(
        QualificationInfo.archived == False,  # noqa: E712
        sql_col(QualificationInfo.sms_signature).is_not(None),
        signature_expr != "",
    )
    if search.strip():
        term = f"%{search.strip()}%"
        query = query.where(sql_col(QualificationInfo.sms_signature).ilike(term))
    grouped = query.group_by(signature_expr).subquery()
    total = session.exec(select(func.count()).select_from(grouped)).one()
    page_rows = session.execute(sa_select(grouped).order_by(
        grouped.c.signature
    ).offset((page - 1) * page_size).limit(page_size)).all()
    signatures = [row.signature for row in page_rows]
    groups: dict[str, dict[str, Any]] = {
        row.signature: {
            "signature": row.signature, "qualification_levels": [],
            "qualification_count": row.qualification_count, "mixed": False,
        }
        for row in page_rows
    }
    if not signatures:
        return {"data": [], "total": total, "page": page, "page_size": page_size}
    items = session.exec(select(QualificationInfo).where(
        QualificationInfo.archived == False,  # noqa: E712
        signature_expr.in_(signatures),
    )).all()
    seen_levels: dict[str, list[str]] = {}
    for item in items:
        signature = (item.sms_signature or "").strip()
        group = groups[signature]
        if signature in seen_levels and seen_levels[signature] != item.qualification_levels:
            group["mixed"] = True
        seen_levels[signature] = item.qualification_levels
        group["qualification_levels"] = sorted(set(group["qualification_levels"] + item.qualification_levels))
    managed_levels = session.exec(select(GlobalSignatureLevel).where(
        sql_col(GlobalSignatureLevel.signature).in_(signatures)
    )).all()
    for managed in managed_levels:
        group = groups[managed.signature]
        group["qualification_levels"] = managed.levels
        group["mixed"] = False
    return {"data": list(groups.values()), "total": total, "page": page, "page_size": page_size}


def _prepare_signature_levels_batch(
    session: SessionDep, body: SignatureLevelsBatch
) -> tuple[list[tuple[str, list[str], list[QualificationInfo]]], list[dict[str, Any]]]:
    if not body.rows:
        raise HTTPException(status_code=400, detail="导入表格不能为空")
    signatures = {row.signature.strip() for row in body.rows}
    items = session.exec(select(QualificationInfo).where(
        QualificationInfo.archived == False,  # noqa: E712
        func.trim(QualificationInfo.sms_signature).in_(signatures),
    )).all()
    by_key: dict[str, list[QualificationInfo]] = {}
    for item in items:
        by_key.setdefault((item.sms_signature or "").strip(), []).append(item)
    prepared: list[tuple[str, list[str], list[QualificationInfo]]] = []
    errors: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, row in enumerate(body.rows, 2):
        row_number = row.row_number or index
        signature = row.signature.strip()
        levels = list(dict.fromkeys(part for part in re.split(r"[、,，;；\s]+", row.levels.strip()) if part))
        reason = ""
        if not signature:
            reason = "短信签名不能为空"
        elif not levels or any(level not in {"P0", "P1", "P2"} for level in levels):
            reason = "资质级别只能填写 P0、P1、P2"
        elif signature in seen:
            reason = "短信签名重复"
        elif signature not in by_key:
            reason = "未找到对应的报备资质"
        if reason:
            errors.append({"row": row_number, "reason": reason})
        else:
            prepared.append((signature, levels, by_key[signature]))
        seen.add(signature)
    return prepared, errors


@router.post("/signature-levels/batch/preview", dependencies=[read_perm])
def preview_signature_levels_batch(session: SessionDep, body: SignatureLevelsBatch) -> Any:
    prepared, errors = _prepare_signature_levels_batch(session, body)
    return {
        "matched_count": len(prepared),
        "qualification_count": sum(len(items) for _, _, items in prepared),
        "errors": errors,
    }


@router.post("/signature-levels/batch", dependencies=[write_perm])
def apply_signature_levels_batch(session: SessionDep, body: SignatureLevelsBatch) -> Any:
    prepared, errors = _prepare_signature_levels_batch(session, body)
    if not prepared:
        raise HTTPException(
            status_code=400,
            detail={"message": "没有可保存的有效签名记录", "errors": errors},
        )
    updated_count = 0
    for signature, levels, items in prepared:
        managed = session.get(GlobalSignatureLevel, signature)
        if managed is None:
            managed = GlobalSignatureLevel(signature=signature)
        managed.levels = levels
        session.add(managed)
        for item in items:
            item.qualification_levels = levels
            session.add(item)
        updated_count += len(items)
    session.commit()
    return {
        "updated_count": updated_count,
        "matched_count": len(prepared),
        "skipped_count": len(errors),
        "errors": errors,
    }


@router.put("/signature-levels", dependencies=[write_perm])
def update_signature_levels(session: SessionDep, body: SignatureLevelsUpdate) -> Any:
    signature = body.signature.strip()
    if not signature:
        raise HTTPException(status_code=400, detail="短信签名不能为空")
    items = session.exec(select(QualificationInfo).where(
        QualificationInfo.archived == False,  # noqa: E712
        func.trim(QualificationInfo.sms_signature) == signature,
    )).all()
    if not items:
        raise HTTPException(status_code=404, detail="未找到对应的报备资质")
    levels: list[str] = [str(level) for level in dict.fromkeys(body.levels)]
    managed = session.get(GlobalSignatureLevel, signature)
    if managed is None:
        managed = GlobalSignatureLevel(signature=signature)
    managed.levels = levels
    session.add(managed)
    for item in items:
        item.qualification_levels = levels
        session.add(item)
    session.commit()
    return {"updated_count": len(items)}


@router.get("/{id}", dependencies=[read_perm], response_model=QualificationInfoPublic)
def read_qualification(*, session: SessionDep, id: uuid.UUID) -> Any:
    db_obj = get_qualification(session=session, id=id)
    if not db_obj:
        raise HTTPException(status_code=404, detail="资质信息不存在")
    return db_obj


@router.patch("/{id}", dependencies=[write_perm], response_model=QualificationInfoPublic)
def update_qualification_endpoint(
    *,
    session: SessionDep,
    id: uuid.UUID,
    update: QualificationInfoUpdate,
    current_user: CurrentUser,
    request: Request,
) -> Any:
    db_obj = get_qualification(session=session, id=id)
    if not db_obj:
        raise HTTPException(status_code=404, detail="资质信息不存在")
    _sync_diversion_short_link(update)
    result = update_qualification(session=session, db_obj=db_obj, update=update)
    log_operation(
        session=session,
        user=current_user,
        user_ip=request.client.host if request.client else "",
        module="qualifications",
        action="update",
        target=result.enterprise_name or str(id),
    )
    return result


@router.post("/batch-delete", dependencies=[write_perm])
def batch_delete_qualifications(
    *,
    session: SessionDep,
    body: QualificationBatchDelete,
    current_user: CurrentUser,
    request: Request,
) -> Any:
    deleted_count = 0
    for qualification_id in body.ids:
        db_obj = get_qualification(session=session, id=qualification_id)
        if not db_obj:
            continue
        target = db_obj.enterprise_name or str(qualification_id)
        delete_qualification(session=session, db_obj=db_obj)
        log_operation(
            session=session,
            user=current_user,
            user_ip=request.client.host if request.client else "",
            module="qualifications",
            action="batch_delete",
            target=target,
        )
        deleted_count += 1
    return {"deleted_count": deleted_count}


@router.post("/delete-by-importer", dependencies=[write_perm])
def delete_qualifications_by_importer(
    *, session: SessionDep, imported_by_id: uuid.UUID,
    library: Literal["primary", "backup"], current_user: CurrentUser, request: Request,
) -> dict[str, int]:
    items = session.exec(select(QualificationInfo).where(
        QualificationInfo.imported_by_id == imported_by_id,
        QualificationInfo.library == library,
        QualificationInfo.archived == False,  # noqa: E712
    )).all()
    for item in items:
        delete_qualification(session=session, db_obj=item)
    log_operation(
        session=session, user=current_user,
        user_ip=request.client.host if request.client else "",
        module="qualifications", action="delete_by_importer",
        target=str(imported_by_id), detail=f"{library} 删除 {len(items)} 条",
    )
    return {"deleted_count": len(items)}


@router.delete("/{id}", dependencies=[write_perm])
def delete_qualification_endpoint(
    *, session: SessionDep, id: uuid.UUID, current_user: CurrentUser, request: Request
) -> Message:
    db_obj = get_qualification(session=session, id=id)
    if not db_obj:
        raise HTTPException(status_code=404, detail="资质信息不存在")
    target = db_obj.enterprise_name or str(id)
    delete_qualification(session=session, db_obj=db_obj)
    log_operation(
        session=session,
        user=current_user,
        user_ip=request.client.host if request.client else "",
        module="qualifications",
        action="delete",
        target=target,
    )
    return Message(message="资质信息删除成功")


_DELETE_HEADERS = ("短信签名", "开始时间", "结束时间")


def _delete_cell_text(value: Any) -> str:
    if isinstance(value, datetime):
        if value.time() == time.min:
            return value.date().isoformat()
        return value.isoformat(sep=" ")
    if isinstance(value, date):
        return value.isoformat()
    return str(value).strip() if value is not None else ""


def _parse_qualification_delete_rows(content: bytes, filename: str) -> list[tuple[int, str, str, str]]:
    """解析批量删除清单，返回 (行号, 签名, 开始时间, 结束时间)，跳过空行。"""
    lower = filename.lower()
    if lower.endswith(".csv"):
        try:
            raw_rows = list(csv.reader(io.StringIO(content.decode("utf-8-sig"))))
        except (UnicodeDecodeError, csv.Error):
            raise HTTPException(status_code=400, detail="无法解析 CSV 文件，请使用 UTF-8 编码或改用 .xlsx")
    elif lower.endswith(".xlsx"):
        try:
            wb = load_workbook(io.BytesIO(content))
        except Exception:
            raise HTTPException(status_code=400, detail="无法解析 Excel 文件，请检查文件格式")
        raw_rows = [list(row) for row in wb.active.iter_rows(values_only=True)]
    else:
        raise HTTPException(status_code=400, detail="仅支持 .xlsx 或 .csv 文件")
    if not raw_rows:
        raise HTTPException(status_code=400, detail="文件为空")

    cells = [[_delete_cell_text(c) for c in row] for row in raw_rows]
    col = {name: cells[0].index(name) for name in _DELETE_HEADERS if name in cells[0]}
    has_header = bool(col)
    for offset, name in enumerate(_DELETE_HEADERS):
        col.setdefault(name, offset)

    def pick(row: list[str], name: str) -> str:
        idx = col[name]
        return row[idx] if idx < len(row) else ""

    rows: list[tuple[int, str, str, str]] = []
    body = cells[1:] if has_header else cells
    for row_idx, row in enumerate(body, start=2 if has_header else 1):
        if not any(row):
            continue
        rows.append((row_idx, pick(row, "短信签名"), pick(row, "开始时间"), pick(row, "结束时间")))
    return rows


def _parse_delete_time(text: str) -> tuple[datetime, bool] | None:
    """解析本地时间文本，返回 (datetime, 是否带时分)。"""
    normalized = text.replace("/", "-").strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(normalized, fmt), True
        except ValueError:
            continue
    try:
        return datetime.strptime(normalized, "%Y-%m-%d"), False
    except ValueError:
        return None


_DELETE_TIME_TOLERANCE = timedelta(seconds=2)


def _resolve_delete_window(start_text: str, end_text: str) -> tuple[datetime, datetime] | None:
    """把开始/结束文本转为 UTC 窗口 [start, end)。

    精确到秒的时间前后各放宽 2 秒容错：客户上传与系统落地存在秒级延迟
    （如 17 秒上传、18 秒落地），零容错会把整批误判成「时间不符」。
    只填日期的窗口已是整天，无需容错。
    """
    start = _parse_delete_time(start_text)
    if start is None:
        return None
    local_tz = get_timezone()  # type: ignore[no-untyped-call]
    start_at, start_has_time = start
    start_utc = start_at.replace(tzinfo=start_at.tzinfo or local_tz).astimezone(timezone.utc)
    if start_has_time:
        start_utc -= _DELETE_TIME_TOLERANCE
    if not end_text:
        span = timedelta(seconds=1) if start_has_time else timedelta(days=1)
        end_utc = start_at.replace(tzinfo=start_at.tzinfo or local_tz).astimezone(timezone.utc) + span
        if start_has_time:
            end_utc += _DELETE_TIME_TOLERANCE
        return start_utc, end_utc
    end = _parse_delete_time(end_text)
    if end is None:
        return None
    end_at, end_has_time = end
    end_utc = end_at.replace(tzinfo=end_at.tzinfo or local_tz).astimezone(timezone.utc)
    if not end_has_time:
        end_utc += timedelta(days=1)
    else:
        end_utc += _DELETE_TIME_TOLERANCE
    return start_utc, end_utc


def _as_utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _match_delete_rows(
    session: SessionDep, rows: list[tuple[int, str, str, str]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[QualificationInfo]]:
    matched: list[dict[str, Any]] = []
    unmatched: list[dict[str, Any]] = []
    targets: list[QualificationInfo] = []

    # 先解析出所有有效行，再一次批量查出全部候选资质。
    # 不能逐行查库：sms_signature 等值查询在大表上是全表扫描，几百行清单会累计超时。
    pending: list[tuple[dict[str, Any], datetime, datetime]] = []
    signatures: set[str] = set()
    for row_idx, signature, start_text, end_text in rows:
        entry = {"row": row_idx, "signature": signature, "start": start_text or None, "end": end_text or None}
        if not signature:
            unmatched.append({**entry, "reason": "签名为空"})
            continue
        window = _resolve_delete_window(start_text, end_text)
        if window is None:
            unmatched.append({**entry, "reason": "时间格式无效"})
            continue
        pending.append((entry, *window))
        signatures.add(signature)

    candidates_by_signature: dict[str, list[QualificationInfo]] = {}
    if signatures:
        existing = session.exec(
            select(QualificationInfo).where(
                sql_col(QualificationInfo.sms_signature).in_(signatures),
                QualificationInfo.archived == False,  # noqa: E712
            )
        ).all()
        for q in existing:
            candidates_by_signature.setdefault(q.sms_signature or "", []).append(q)

    for entry, start_utc, end_utc in pending:
        existing = candidates_by_signature.get(entry["signature"], [])
        hits = [q for q in existing if start_utc <= _as_utc(q.created_at) < end_utc]
        if not existing:
            unmatched.append({**entry, "reason": "签名不存在"})
        elif not hits:
            unmatched.append({**entry, "reason": "时间不符"})
        else:
            targets.extend(hits)
            matched.append({
                **entry,
                "records": [
                    {
                        "id": str(q.id),
                        "enterprise_name": q.enterprise_name,
                        "library": q.library,
                        "created_at": q.created_at,
                    }
                    for q in hits
                ],
            })
    # 未匹配原因按源表行号排序，便于用户对照原文件逐行核对。
    unmatched.sort(key=lambda item: item["row"])
    return matched, unmatched, targets


@router.post("/import/parse-delete", dependencies=[write_perm])
def parse_qualification_delete_list(*, session: SessionDep, file: UploadFile = File(...)) -> Any:
    rows = _parse_qualification_delete_rows(file.file.read(), file.filename or "")
    matched, unmatched, _targets = _match_delete_rows(session, rows)
    return {
        "total": len(rows),
        "matched_count": len({record["id"] for m in matched for record in m["records"]}),
        "matched": matched,
        "unmatched": unmatched,
    }


@router.post("/import/delete", dependencies=[write_perm])
def delete_qualifications_by_import(
    *, session: SessionDep, file: UploadFile = File(...), current_user: CurrentUser, request: Request
) -> Any:
    rows = _parse_qualification_delete_rows(file.file.read(), file.filename or "")
    matched, unmatched, targets = _match_delete_rows(session, rows)
    unique_targets = list({item.id: item for item in targets}.values())
    for db_obj in unique_targets:
        delete_qualification(session=session, db_obj=db_obj)
    deleted_count = len(unique_targets)
    log_operation(
        session=session,
        user=current_user,
        user_ip=request.client.host if request.client else "",
        module="qualifications",
        action="import_batch_delete",
        target="导入删除清单",
        detail=f"共 {len(rows)} 行，删除 {deleted_count} 条，未匹配 {len(unmatched)} 条",
    )
    return {
        "total": len(rows),
        "matched_count": deleted_count,
        "matched": matched,
        "unmatched": unmatched,
        "deleted_count": deleted_count,
    }
