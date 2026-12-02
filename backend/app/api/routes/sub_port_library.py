"""子端口库 API 路由。"""

import io
import re
import uuid
from datetime import date, datetime
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from openpyxl import Workbook, load_workbook
from openpyxl.drawing.image import Image as XLImage
from pydantic import BaseModel

from app.api.deps import SessionDep, require_permission
from app.core.storage import get_storage
from app.crud.export_group import get_export_group
from app.crud.file_attachment import get_file_attachments_by_entity
from app.crud.sub_port_record import (
    create_sub_port_record,
    delete_sub_port_record,
    delete_sub_port_records,
    get_by_main_and_sub,
    get_main_port_names,
    get_sub_port_record,
    list_records_by_sub_port,
    list_sub_port_filter_options,
    list_sub_port_records,
    overwrite_sub_port_record,
    rename_main_port_records,
    update_sub_port_record,
    update_sub_port_record_statuses,
)
from app.models import (
    SUB_PORT_STATUSES,
    ExportGroup,
    Message,
    SubPortBatchDelete,
    SubPortRecord,
    SubPortRecordCreate,
    SubPortRecordPublic,
    SubPortRecordsPublic,
    SubPortRecordUpdate,
)
from app.services.excel_image_extractor import (
    extract_cell_images_from_xlsx,
    extract_images_from_xlsx,
    upload_import_images,
)

router = APIRouter(prefix="/sub-port-library", tags=["sub-port-library"])


class MainPortRename(BaseModel):
    main_port_number: str
    carrier: str
    name: str
    record_id: uuid.UUID | None = None

read_perm = Depends(require_permission("sub_port:read"))
write_perm = Depends(require_permission("sub_port:write"))
import_perm = Depends(require_permission("sub_port:import"))

FIXED_HEADERS = ("状态", "子端口号", "主端口号")
FIXED_FIELD_NAMES = {"main_port_number", "sub_port_number", "port_sub_extension"}
PRIORITY_FIELD_NAMES = ("operation_type", "port_full_number")
SUPPLEMENTAL_FIELDS = (
    ("carrier", "运营商"),
    ("resource_name", "命名"),
    ("is_four_category", "是否四类"),
    ("has_chatbot_registration", "是否包含Chatbot注册"),
    ("chatbot_description", "Chatbot描述信息"),
    ("chatbot_category", "Chatbot分类"),
    ("other_proof", "其他举证图片"),
    ("sub_port_failure_reason", "子端口失败原因"),
)
SUPPLEMENTAL_FIELD_NAMES = {name for name, _label in SUPPLEMENTAL_FIELDS}
DELETE_MAIN_ALIASES = {"主端口号", "主端口"}
DELETE_SUB_ALIASES = {"子端口号", "子端口"}
UNICOM_BUSINESS_TYPES = {
    "A01-金融推销（包含贷款理财和保险推销）", "A02-零售业推销", "A03-电信业务宣传",
    "A04-网络游戏推广", "A05-教育培训推销", "A06-房产中介推销",
    "A07-股票证券推销", "A08-医疗卫生推销", "A09-猎头招聘推广",
    "A10-旅游推广", "A11-其它营销类别", "B01-操作验证", "B02-民生服务",
    "B03-业务提醒（非金融类）", "B04-业务提醒（金融类）", "B05-还款通知",
    "B06-其他业务管理服务类", "C01-非应急公益性", "C02-应急公益性",
}


def _cell_text(value: Any, number_format: str = "") -> str:
    if isinstance(value, datetime):
        if value.time().isoformat() == "00:00:00" and not any(
            marker in number_format.lower() for marker in ("h", "s")
        ):
            return value.date().isoformat()
        return value.isoformat(sep=" ")
    if isinstance(value, date):
        return value.isoformat()
    return str(value).strip() if value is not None else ""


def _export_cell_value(value: Any) -> Any:
    """Never export provider-specific image formulas as broken Excel refs."""
    if isinstance(value, str) and "DISPIMG(" in value.upper():
        return ""
    return value


def _load_group(session: SessionDep, group_id: uuid.UUID) -> ExportGroup:
    group = get_export_group(session=session, id=group_id)
    if not group:
        raise HTTPException(status_code=404, detail="字段组不存在")
    return group


def _validate_status(status: str) -> str:
    if status not in SUB_PORT_STATUSES:
        raise HTTPException(
            status_code=400,
            detail=f"状态必须是 {'、'.join(SUB_PORT_STATUSES)} 之一",
        )
    return status


def _check_unique(
    session: SessionDep,
    main_port_number: str,
    sub_port_number: str,
    exclude_id: uuid.UUID | None = None,
) -> None:
    existing = get_by_main_and_sub(
        session=session,
        main_port_number=main_port_number,
        sub_port_number=sub_port_number,
    )
    if existing and existing.id != exclude_id:
        raise HTTPException(
            status_code=400,
            detail=(
                f"子端口号已存在：主端口号 {main_port_number} "
                f"下已存在子端口号 {sub_port_number}"
            ),
        )


def _sorted_fields(group: ExportGroup) -> list:
    return sorted(group.fields, key=lambda f: f.sort_order)


def _sub_port_value_fields(group: ExportGroup) -> list[tuple[str, str]]:
    fields = [
        (field.field_name, field.field_label)
        for field in _sorted_fields(group)
        if field.field_name not in FIXED_FIELD_NAMES
        and field.field_name not in SUPPLEMENTAL_FIELD_NAMES
    ]
    seen_names = {name for name, _ in fields}
    seen_labels = {label for _, label in fields}
    for name, label in SUPPLEMENTAL_FIELDS:
        if name not in seen_names and label not in seen_labels:
            fields.append((name, label))
            seen_names.add(name)
            seen_labels.add(label)
    return fields


def _template_headers(group: ExportGroup) -> list[str]:
    fields = _sub_port_value_fields(group)
    fields_by_name = dict(fields)
    headers = ["状态"]
    used: set[str] = set()

    for name in PRIORITY_FIELD_NAMES[:1]:
        if name in fields_by_name:
            headers.append(fields_by_name[name])
            used.add(name)
    headers.extend(["子端口号", "主端口号"])
    for name in PRIORITY_FIELD_NAMES[1:]:
        if name in fields_by_name:
            headers.append(fields_by_name[name])
            used.add(name)

    for name, label in fields:
        if name not in used:
            headers.append(label)
    return headers


def _normalize_header(header: str) -> str:
    return re.sub(r"\s+", "", header).lower()


def _header_to_field(group: ExportGroup) -> dict[str, str]:
    """表头文本（归一化） -> 数据键（固定列 + 字段组字段 label）。"""
    mapping: dict[str, str] = {}
    for header in FIXED_HEADERS:
        mapping.setdefault(_normalize_header(header), header)
    for name, label in _sub_port_value_fields(group):
        mapping.setdefault(_normalize_header(label), name)
    return mapping


def _parse_sub_port_excel(
    content: bytes, group: ExportGroup
) -> tuple[list[str], list[dict], list[dict], int]:
    """解析导入 Excel，返回 (headers, records, errors, total_data_rows)。"""
    try:
        wb = load_workbook(io.BytesIO(content))
    except Exception:
        raise HTTPException(
            status_code=400, detail="无法解析 Excel 文件，请检查文件格式"
        )
    ws = wb.active
    rows = list(ws.iter_rows())
    if len(rows) < 1:
        raise HTTPException(status_code=400, detail="文件为空，请导入有效的 Excel 文件")

    headers = [_cell_text(c.value, c.number_format) for c in rows[0]]
    header_to_field = _header_to_field(group)

    col_map: dict[str, int] = {}
    for col_idx, header in enumerate(headers):
        norm = _normalize_header(header)
        if norm in header_to_field:
            col_map.setdefault(header_to_field[norm], col_idx)

    for required in ("主端口号", "子端口号"):
        if required not in col_map:
            raise HTTPException(
                status_code=400,
                detail=f"缺少必要的表头列：{required}，请使用导入模板",
            )

    group_fields = _sub_port_value_fields(group)
    records: list[dict] = []
    errors: list[dict] = []
    seen: set[tuple[str, str]] = set()
    total_data_rows = 0

    for row_idx, row in enumerate(rows[1:], start=2):
        values = [_cell_text(c.value, c.number_format) for c in row]
        if all(v == "" for v in values):
            continue
        total_data_rows += 1

        main_port_number = (
            values[col_map["主端口号"]] if col_map["主端口号"] < len(values) else ""
        )
        sub_port_number = (
            values[col_map["子端口号"]] if col_map["子端口号"] < len(values) else ""
        )
        status = (
            values[col_map["状态"]]
            if col_map.get("状态") is not None and col_map["状态"] < len(values)
            else ""
        )

        if not main_port_number:
            errors.append(
                {
                    "row": row_idx,
                    "field": "主端口号",
                    "value": "",
                    "reason": "主端口号为空",
                    "suggestion": "请填写主端口号",
                }
            )
            continue
        if not sub_port_number:
            errors.append(
                {
                    "row": row_idx,
                    "field": "子端口号",
                    "value": "",
                    "reason": "子端口号为空",
                    "suggestion": "请填写子端口号",
                }
            )
            continue
        if status and status not in SUB_PORT_STATUSES:
            errors.append(
                {
                    "row": row_idx,
                    "field": "状态",
                    "value": status,
                    "reason": f"状态必须是 {'、'.join(SUB_PORT_STATUSES)} 之一",
                    "suggestion": "请填写：在线、下线 或 整改",
                }
            )
            continue
        key = (main_port_number, sub_port_number)
        if key in seen:
            errors.append(
                {
                    "row": row_idx,
                    "field": "主端口号+子端口号",
                    "value": f"{main_port_number} / {sub_port_number}",
                    "reason": "文件内存在重复的主端口号+子端口号",
                    "suggestion": "同一组合仅保留一行，请删除重复行",
                }
            )
            continue
        if not status:
            status = "在线"
        seen.add(key)

        field_values: dict[str, str] = {}
        for field_name, _label in group_fields:
            col_idx = col_map.get(field_name)
            value = (
                values[col_idx] if col_idx is not None and col_idx < len(values) else ""
            )
            field_values[field_name] = value
        if not field_values.get("carrier"):
            matches = [
                carrier for carrier in ("联通", "电信", "移动", "广电")
                if carrier in group.name
            ]
            if len(matches) == 1:
                field_values["carrier"] = f"中国{matches[0]}"

        records.append(
            {
                "source_row": row_idx,
                "main_port_number": main_port_number,
                "sub_port_number": sub_port_number,
                "status": status,
                "field_values": field_values,
            }
        )

    return headers, records, errors, total_data_rows


def _parse_delete_list(content: bytes) -> list[tuple[str, str]]:
    """解析删除清单，返回去重后的 (主端口号, 子端口号) 列表。"""
    try:
        wb = load_workbook(io.BytesIO(content))
    except Exception:
        raise HTTPException(
            status_code=400, detail="无法解析 Excel 文件，请检查文件格式"
        )
    ws = wb.active
    rows = list(ws.iter_rows(values_only=True))
    if len(rows) < 1:
        raise HTTPException(status_code=400, detail="文件为空")

    main_col: int | None = None
    sub_col: int | None = None
    data_start = 0
    header_row = [_cell_text(c) for c in rows[0]]
    for col_idx, header in enumerate(header_row[:4]):
        if header in DELETE_MAIN_ALIASES and main_col is None:
            main_col = col_idx
        elif header in DELETE_SUB_ALIASES and sub_col is None:
            sub_col = col_idx
    if main_col is not None or sub_col is not None:
        data_start = 1
    if main_col is None:
        main_col = 0
    if sub_col is None:
        sub_col = 1

    pairs: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for row in rows[data_start:]:
        values = [_cell_text(c) for c in row]
        if all(v == "" for v in values):
            continue
        main_port_number = values[main_col] if main_col < len(values) else ""
        sub_port_number = (
            values[sub_col] if sub_col is not None and sub_col < len(values) else ""
        )
        if not main_port_number or not sub_port_number:
            continue
        key = (main_port_number, sub_port_number)
        if key not in seen:
            seen.add(key)
            pairs.append(key)
    return pairs


def _target_detail(target: tuple[str, str]) -> dict[str, str]:
    return {
        "main_port_number": target[0],
        "sub_port_number": target[1],
    }


def _embed_export_image(ws, cell_ref: str, image_bytes: bytes) -> io.BytesIO | None:
    """Embed an attachment into an export cell and keep its stream alive."""
    stream = io.BytesIO(image_bytes)
    try:
        image = XLImage(stream)
    except Exception:
        return None

    max_width_px = 120
    max_height_px = 80
    width = image.width or max_width_px
    height = image.height or max_height_px
    scale = min(max_width_px / width, max_height_px / height)
    image.width = max(1, int(width * scale))
    image.height = max(1, int(height * scale))
    ws.add_image(image, cell_ref)

    cell = ws[cell_ref]
    ws.row_dimensions[cell.row].height = max(
        ws.row_dimensions[cell.row].height or 15,
        image.height * 0.75 + 6,
    )
    column = ws.column_dimensions[cell.column_letter]
    column.width = max(column.width or 0, min(max(image.width / 7 + 2, 14), 24))
    return stream


@router.get("/template", dependencies=[import_perm])
def download_template(*, session: SessionDep, group_id: uuid.UUID) -> Any:
    group = _load_group(session, group_id)

    wb = Workbook()
    ws = wb.active
    ws.title = "子端口数据"
    headers = _template_headers(group)
    for col, header in enumerate(headers, 1):
        ws.cell(row=1, column=col, value=header)

    instructions = wb.create_sheet("填写说明")
    instructions.cell(row=1, column=1, value="子端口数据导入填写说明")
    field_labels = "、".join(label for _, label in _sub_port_value_fields(group))
    notes = [
        "1. 主端口号、子端口号为必填项，不能为空；",
        "2. 状态为单选：在线 / 下线 / 整改，留空默认为“在线”；",
        f"3. 其余列为当前字段组“{group.name}”及子端口库补充字段，选填；",
        "4. 导入时“主端口号+子端口号”不能与库内已有记录重复，重复行会报错并跳过；",
        "5. 同一文件内不允许出现重复的“主端口号+子端口号”组合；如出现重复，重复行会报错并跳过。",
    ]
    if field_labels:
        notes.append(f"6. 当前可导入的选填字段：{field_labels}。")
    for row_idx, note in enumerate(notes, 2):
        instructions.cell(row=row_idx, column=1, value=note)

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)
    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote('子端口数据导入模板.xlsx')}"
        },
    )


@router.post("/import/preview", dependencies=[import_perm])
def preview_import(
    *,
    session: SessionDep,
    file: UploadFile = File(...),
    group_id: uuid.UUID = Form(...),
) -> Any:
    group = _load_group(session, group_id)
    if not file.filename or not file.filename.endswith((".xlsx", ".xls")):
        raise HTTPException(status_code=400, detail="仅支持 .xlsx 或 .xls 文件")
    headers, records, errors, total_data_rows = _parse_sub_port_excel(
        file.file.read(), group
    )

    header_to_field = _header_to_field(group)
    recognized_headers = [
        h for h in headers if h and _normalize_header(h) in header_to_field
    ]
    unrecognized = [
        h
        for h in headers
        if h and _normalize_header(h) not in header_to_field and h not in ("", "None")
    ]

    preview_rows = []
    for record in records[:5]:
        row_data: dict[str, str] = {}
        for header in recognized_headers:
            key = header_to_field[_normalize_header(header)]
            if key == "主端口号":
                row_data[header] = record["main_port_number"]
            elif key == "子端口号":
                row_data[header] = record["sub_port_number"]
            elif key == "状态":
                row_data[header] = record["status"]
            else:
                row_data[header] = record["field_values"].get(key, "")
        preview_rows.append(row_data)

    return {
        "headers": headers,
        "rows": preview_rows,
        "unrecognized_headers": unrecognized,
        "total_data_rows": total_data_rows,
    }


@router.get("/import/status-template", dependencies=[import_perm])
def download_status_template() -> Any:
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["子端口号", "状态", "主端口号（可选）"])
    sheet.append(["123456", "整改", ""])
    output = io.BytesIO()
    workbook.save(output)
    output.seek(0)
    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote('子端口状态批量修改模板.xlsx')}"},
    )


@router.post("/import/status", dependencies=[import_perm])
def import_sub_port_statuses(
    *, session: SessionDep, file: UploadFile = File(...)
) -> Any:
    if not file.filename or not file.filename.endswith((".xlsx", ".xls")):
        raise HTTPException(status_code=400, detail="仅支持 .xlsx 或 .xls 文件")
    try:
        workbook = load_workbook(io.BytesIO(file.file.read()))
    except Exception:
        raise HTTPException(status_code=400, detail="无法解析 Excel 文件")
    rows = list(workbook.active.iter_rows(values_only=True))
    if not rows:
        raise HTTPException(status_code=400, detail="文件为空")
    headers = [_cell_text(cell) for cell in rows[0]]
    required = ("子端口号", "状态")
    if any(header not in headers for header in required):
        raise HTTPException(status_code=400, detail="需要子端口号、状态两列")
    columns = {header: headers.index(header) for header in required}
    if "主端口号" in headers:
        columns["主端口号"] = headers.index("主端口号")
    elif "主端口号（可选）" in headers:
        columns["主端口号"] = headers.index("主端口号（可选）")
    updates: list[tuple[SubPortRecord, str]] = []
    errors: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for row_number, row in enumerate(rows[1:], 2):
        if all(cell is None or _cell_text(cell) == "" for cell in row):
            continue
        values = {
            header: _cell_text(row[index]) if index < len(row) else ""
            for header, index in columns.items()
        }
        main_port = values.get("主端口号", "")
        sub_port = values["子端口号"]
        status = values["状态"]
        if not sub_port:
            errors.append({"row": row_number, "reason": "子端口号不能为空"})
            continue
        if status not in SUB_PORT_STATUSES:
            errors.append({"row": row_number, "reason": "状态必须是在线、下线或整改"})
            continue
        key = (main_port, sub_port)
        if key in seen:
            errors.append({"row": row_number, "reason": "文件内存在重复子端口"})
            continue
        seen.add(key)
        matches = (
            [get_by_main_and_sub(session=session, main_port_number=main_port, sub_port_number=sub_port)]
            if main_port else list_records_by_sub_port(session=session, sub_port_number=sub_port)
        )
        if len(matches) > 1:
            errors.append({"row": row_number, "reason": "子端口号对应多个主端口，请填写主端口号"})
            continue
        record = matches[0] if matches else None
        if not record:
            errors.append({"row": row_number, "reason": "子端口记录不存在"})
            continue
        updates.append((record, status))
    updated_count = update_sub_port_record_statuses(session=session, updates=updates)
    return {"updated_count": updated_count, "error_count": len(errors), "errors": errors}


@router.post("/import", dependencies=[import_perm])
def import_sub_ports(
    *,
    session: SessionDep,
    file: UploadFile = File(...),
    group_id: uuid.UUID = Form(...),
    overwrite: bool = Form(False),
) -> Any:
    group = _load_group(session, group_id)
    if not file.filename or not file.filename.endswith((".xlsx", ".xls")):
        raise HTTPException(status_code=400, detail="仅支持 .xlsx 或 .xls 文件")
    content = file.file.read()
    headers, records, errors, total_data_rows = _parse_sub_port_excel(content, group)
    main_port_names = get_main_port_names(
        session=session,
        main_port_numbers={record["main_port_number"] for record in records},
    )

    importable_records = []
    imported_objects: list[SubPortRecord] = []
    old_attachments = []
    data_row_indices: list[int] = []
    for record in records:
        values = record["field_values"]
        if not values.get("resource_name"):
            inherited_name = main_port_names.get(
                (record["main_port_number"], values.get("carrier", ""))
            )
            if inherited_name:
                values["resource_name"] = inherited_name
        existing = get_by_main_and_sub(
            session=session,
            main_port_number=record["main_port_number"],
            sub_port_number=record["sub_port_number"],
        )
        if existing and not overwrite:
            errors.append(
                {
                    "row": record["source_row"],
                    "field": "主端口号+子端口号",
                    "value": f'{record["main_port_number"]} / {record["sub_port_number"]}',
                    "reason": "子端口号已存在，导入不会覆盖已有记录",
                    "suggestion": "请删除重复子端口，或先在子端口库中删除旧记录后重新导入",
                }
            )
        elif existing:
            old_attachments.extend(get_file_attachments_by_entity(
                session=session, entity_type="sub_port_record", entity_id=existing.id
            ))
            importable_records.append(record)
            imported_objects.append(
                overwrite_sub_port_record(
                    session=session,
                    db_obj=existing,
                    status=record["status"],
                    field_values=record["field_values"],
                )
            )
            data_row_indices.append(record["source_row"])
        else:
            importable_records.append(record)
            db_record = {k: v for k, v in record.items() if k != "source_row"}
            db_obj = SubPortRecord(**db_record)
            session.add(db_obj)
            imported_objects.append(db_obj)
            data_row_indices.append(record["source_row"])

    warnings: list[str] = []
    if imported_objects:
        session.flush()
        if file.filename.endswith(".xlsx"):
            all_images: list = []
            try:
                all_images.extend(
                    extract_cell_images_from_xlsx(
                        content,
                        headers=headers,
                        data_row_indices=data_row_indices,
                    )
                )
            except Exception as e:
                warnings.append(f"单元格图片提取失败: {e}")
            try:
                all_images.extend(
                    extract_images_from_xlsx(
                        content,
                        headers=headers,
                        data_row_indices=data_row_indices,
                    )
                )
            except Exception as e:
                warnings.append(f"浮动图片提取失败: {e}")
            if all_images:
                _, img_warnings, img_errors = upload_import_images(
                    images=all_images,
                    objects=imported_objects,
                    entity_type="sub_port_record",
                    session=session,
                )
                warnings.extend(img_warnings)
                errors.extend(img_errors)
    old_attachment_paths = [attachment.stored_path for attachment in old_attachments]
    for attachment in old_attachments:
        session.delete(attachment)
    session.commit()
    if old_attachment_paths:
        storage = get_storage()
        for path in old_attachment_paths:
            try:
                storage.delete(path)
            except Exception as exc:
                warnings.append(f"旧附件清理失败: {exc}")

    success_count = len(importable_records)
    return {
        "total": total_data_rows,
        "success_count": success_count,
        "error_count": len(errors),
        "errors": errors,
        "warnings": warnings,
        "message": f"导入完成：成功 {success_count} 条，失败 {len(errors)} 条",
    }


@router.post("/import/parse-delete", dependencies=[import_perm])
def parse_delete_list_endpoint(
    *, session: SessionDep, file: UploadFile = File(...)
) -> Any:
    if not file.filename or not file.filename.endswith((".xlsx", ".xls")):
        raise HTTPException(status_code=400, detail="仅支持 .xlsx 或 .xls 文件")
    pairs = _parse_delete_list(file.file.read())

    matched: list[dict[str, str]] = []
    unmatched: list[dict[str, str]] = []
    for pair in pairs:
        existing = get_by_main_and_sub(
            session=session,
            main_port_number=pair[0],
            sub_port_number=pair[1],
        )
        (matched if existing else unmatched).append(_target_detail(pair))

    return {
        "matched_count": len(matched),
        "matched": matched,
        "unmatched": unmatched,
        "total": len(pairs),
    }


@router.post("/import/delete", dependencies=[import_perm])
def delete_by_list_endpoint(
    *, session: SessionDep, file: UploadFile = File(...)
) -> Any:
    if not file.filename or not file.filename.endswith((".xlsx", ".xls")):
        raise HTTPException(status_code=400, detail="仅支持 .xlsx 或 .xls 文件")
    pairs = _parse_delete_list(file.file.read())

    deleted_count = 0
    unmatched: list[dict[str, str]] = []
    for pair in pairs:
        existing = get_by_main_and_sub(
            session=session,
            main_port_number=pair[0],
            sub_port_number=pair[1],
        )
        if existing:
            session.delete(existing)
            deleted_count += 1
        else:
            unmatched.append(_target_detail(pair))
    session.commit()

    return {
        "deleted_count": deleted_count,
        "unmatched": unmatched,
        "total": len(pairs),
    }


@router.get("/filter-options", dependencies=[read_perm])
def read_sub_port_filter_options(session: SessionDep, field: str) -> list[str]:
    if field not in ("sub_port_number", "sms_signature", "main_port_number", "carrier"):
        raise HTTPException(status_code=400, detail="不支持的筛选字段")
    return list_sub_port_filter_options(session=session, field=field)


@router.get("", dependencies=[read_perm], response_model=SubPortRecordsPublic)
@router.get(
    "/",
    dependencies=[read_perm],
    include_in_schema=False,
    response_model=SubPortRecordsPublic,
)
def read_sub_port_records(
    session: SessionDep,
    page: int = 1,
    page_size: int = 20,
    keyword: str | None = None,
    status: str | None = None,
    main_port_number: str | None = None,
    sub_port_number: str | None = None,
    sub_port_numbers: list[str] | None = Query(None),
    sms_signatures: list[str] | None = Query(None),
    is_four_category: str | None = None,
    has_chatbot_registration: str | None = None,
    carrier: str | None = None,
    resource_name: str | None = None,
) -> Any:
    records, count = list_sub_port_records(
        session=session,
        page=page,
        page_size=page_size,
        keyword=keyword,
        status=status,
        main_port_number=main_port_number,
        sub_port_number=sub_port_number,
        sub_port_numbers=sub_port_numbers,
        sms_signatures=sms_signatures,
        is_four_category=is_four_category,
        has_chatbot_registration=has_chatbot_registration,
        carrier=carrier,
        resource_name=resource_name,
    )
    return SubPortRecordsPublic(
        data=records, total=count, page=page, page_size=page_size
    )


@router.get("/export", dependencies=[read_perm])
def export_sub_port_records(
    session: SessionDep,
    group_id: uuid.UUID,
    keyword: str | None = None,
    status: str | None = None,
    main_port_number: str | None = None,
    sub_port_number: str | None = None,
    sub_port_numbers: list[str] | None = Query(None),
    sms_signatures: list[str] | None = Query(None),
    is_four_category: str | None = None,
    has_chatbot_registration: str | None = None,
    carrier: str | None = None,
    resource_name: str | None = None,
    ids: str | None = None,
    field_names: str | None = None,
    business_type: str | None = None,
) -> Any:
    group = _load_group(session, group_id)
    if business_type and business_type not in UNICOM_BUSINESS_TYPES:
        raise HTTPException(status_code=400, detail="不支持的联通业务类型")
    selected_ids: list[uuid.UUID] | None = None
    if ids:
        selected_ids = []
        for raw_id in ids.split(","):
            raw_id = raw_id.strip()
            if not raw_id:
                continue
            try:
                selected_ids.append(uuid.UUID(raw_id))
            except ValueError:
                raise HTTPException(status_code=400, detail="ids 参数包含无效 UUID")

    records, _count = list_sub_port_records(
        session=session,
        keyword=keyword,
        status=status,
        main_port_number=main_port_number,
        sub_port_number=sub_port_number,
        sub_port_numbers=sub_port_numbers,
        sms_signatures=sms_signatures,
        is_four_category=is_four_category,
        has_chatbot_registration=has_chatbot_registration,
        carrier=carrier,
        resource_name=resource_name,
        ids=selected_ids,
        skip_pagination=True,
    )

    all_fields = _sub_port_value_fields(group)
    if field_names is not None:
        selected_names = [
            name.strip() for name in field_names.split(",") if name.strip()
        ]
        selected_set = set(selected_names)
        fields = [(name, label) for name, label in all_fields if name in selected_set]
    else:
        fields = all_fields
    if business_type and not any(name == "business_type" for name, _ in fields):
        fields.append(("business_type", "业务类型"))

    wb = Workbook()
    ws = wb.active
    ws.title = "子端口数据"
    headers = ["状态", "子端口号", "主端口号", *[label for _name, label in fields]]
    for col_idx, header in enumerate(headers, 1):
        ws.cell(row=1, column=col_idx, value=header)

    storage = None
    image_streams: list[io.BytesIO] = []
    for row_idx, record in enumerate(records, 2):
        values = [
            record.status,
            record.sub_port_number,
            record.main_port_number,
            *[
                business_type if name == "business_type" and business_type and "联通" in record.field_values.get("carrier", "") else
                _export_cell_value(record.field_values.get(name, ""))
                for name, _label in fields
            ],
        ]
        for col_idx, value in enumerate(values, 1):
            ws.cell(row=row_idx, column=col_idx, value=value)

        attachments = get_file_attachments_by_entity(
            session=session,
            entity_type="sub_port_record",
            entity_id=record.id,
        )
        attachments_by_field = {
            attachment.field_name: attachment
            for attachment in attachments
            if attachment.field_name
        }
        for field_offset, (_name, label) in enumerate(fields, 4):
            attachment = attachments_by_field.get(label)
            if not attachment:
                continue
            cell = ws.cell(row=row_idx, column=field_offset)
            cell.value = None
            try:
                if storage is None:
                    storage = get_storage()
                image_bytes = storage.download(attachment.stored_path)
            except Exception:
                continue
            stream = _embed_export_image(ws, cell.coordinate, image_bytes)
            if stream:
                image_streams.append(stream)

    output = io.BytesIO()
    wb.save(output)
    image_streams.clear()
    output.seek(0)
    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote('子端口库导出.xlsx')}"
        },
    )


@router.post("", dependencies=[write_perm], response_model=SubPortRecordPublic)
@router.post(
    "/",
    dependencies=[write_perm],
    include_in_schema=False,
    response_model=SubPortRecordPublic,
)
def create_sub_port_record_endpoint(
    *, session: SessionDep, create: SubPortRecordCreate
) -> Any:
    _validate_status(create.status)
    _check_unique(session, create.main_port_number, create.sub_port_number)
    return create_sub_port_record(session=session, create=create)


@router.patch("/main-port-name", dependencies=[write_perm])
def rename_main_port(*, session: SessionDep, body: MainPortRename) -> Any:
    main_port_number = body.main_port_number.strip()
    carrier = body.carrier.strip()
    if not main_port_number or not carrier:
        raise HTTPException(status_code=400, detail="请选择主端口号和运营商")
    if body.record_id is not None:
        selected = get_sub_port_record(session=session, id=body.record_id)
        if not selected or selected.main_port_number != main_port_number:
            raise HTTPException(status_code=400, detail="所选子端口不属于该主端口")
        if selected.field_values.get("carrier") not in (None, "", carrier):
            raise HTTPException(status_code=400, detail="已归类记录不能直接改为其他运营商")
    count = rename_main_port_records(
        session=session,
        main_port_number=main_port_number,
        carrier=carrier,
        name=body.name.strip(),
        record_id=body.record_id,
    )
    if not count:
        raise HTTPException(status_code=404, detail="未找到对应的主端口和运营商")
    return {"updated_count": count}


@router.patch("/{id}", dependencies=[write_perm], response_model=SubPortRecordPublic)
def update_sub_port_record_endpoint(
    *, session: SessionDep, id: uuid.UUID, update: SubPortRecordUpdate
) -> Any:
    db_obj = get_sub_port_record(session=session, id=id)
    if not db_obj:
        raise HTTPException(status_code=404, detail="子端口记录不存在")
    data = update.model_dump(exclude_unset=True)
    if "status" in data:
        _validate_status(data["status"])
    new_main = data.get("main_port_number", db_obj.main_port_number)
    new_sub = data.get("sub_port_number", db_obj.sub_port_number)
    _check_unique(session, new_main, new_sub, exclude_id=id)
    return update_sub_port_record(session=session, db_obj=db_obj, update=update)


@router.delete("/{id}", dependencies=[write_perm])
def delete_sub_port_record_endpoint(*, session: SessionDep, id: uuid.UUID) -> Message:
    db_obj = get_sub_port_record(session=session, id=id)
    if not db_obj:
        raise HTTPException(status_code=404, detail="子端口记录不存在")
    delete_sub_port_record(session=session, db_obj=db_obj)
    return Message(message="子端口记录删除成功")


@router.post("/batch-delete", dependencies=[write_perm])
def batch_delete_sub_port_records_endpoint(
    *, session: SessionDep, body: SubPortBatchDelete
) -> Any:
    deleted_count = delete_sub_port_records(session=session, ids=body.ids)
    return {"deleted_count": deleted_count}
