"""Filing tasks API routes — export task management."""

import io
import re
import uuid
import zipfile
from datetime import date, datetime
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from pydantic import BaseModel
from sqlmodel import select

from app.api.deps import CurrentUser, SessionDep, require_permission
from app.core.storage import get_storage
from app.crud.export_group import get_export_group
from app.crud.filing_sub_port_usage import (
    delete_usages_by_task,
    list_usages_by_task,
)
from app.crud.filing_task import (
    create_filing_task as crud_create_filing_task,
)
from app.crud.filing_task import (
    delete_filing_task,
    get_filing_task,
    list_filing_tasks,
)
from app.models import (
    ExportGroup,
    FilingFillOption,
    FilingFillOptionInput,
    FilingTaskCreate,
    FilingTaskDetail,
    FilingTaskPortSummary,
    FilingTaskPublic,
    FilingTaskQualificationSummary,
    FilingTasksPublic,
    Message,
    PortInfo,
    QualificationInfo,
    User,
)
from app.services.export_field_registry import REGISTRY, field_map, field_source
from app.services.operation_log import log_operation
from app.services.sub_port_allocator import (
    MAX_RANGE_SIZE,
    AllocationMode,
    allocate_sub_ports,
)

router = APIRouter(prefix="/filing-tasks", tags=["filing-tasks"])

read_perm = Depends(require_permission("filing:read"))
write_perm = Depends(require_permission("filing:write"))
export_perm = Depends(require_permission("filing:export"))
FILL_OPTION_FIELDS = {"usage_category", "specific_usage", "sms_template_content"}


class FilingTaskBatchDelete(BaseModel):
    ids: list[uuid.UUID]


def get_field_value(
    qualification: QualificationInfo,
    port: PortInfo | None,
    field_name: str,
    allocated_sub_port: str | None = None,
) -> str:
    """Get field value via registry source dispatch."""
    if field_name == "sub_port_number" and allocated_sub_port is not None:
        return allocated_sub_port
    if field_name == "port_sub_extension":
        if port is None:
            return ""
        if allocated_sub_port is not None:
            return allocated_sub_port
        return getattr(port, "sub_port_number", "") or ""
    if field_name == "port_full_number":
        if port is None:
            return ""
        mpn = getattr(port, "main_port_number", "") or ""
        sub = (
            allocated_sub_port
            if allocated_sub_port is not None
            else getattr(port, "sub_port_number", "") or ""
        )
        return mpn + sub if mpn and sub else mpn or sub or ""
    source = field_source(field_name)
    if source is None:
        return ""
    if source in ("image_qualification", "image_port"):
        return "[图片]"
    # 端口字段名 → 模型属性名 别名映射（如 port_enterprise_name → enterprise_name）
    _PORT_ALIAS: dict[str, str] = {
        "port_enterprise_name": "enterprise_name",
    }
    if source == "port":
        if port is None:
            return ""
        attr = _PORT_ALIAS.get(field_name, field_name)
        value = getattr(port, attr, "")
        if field_name == "handler_phone" and not value:
            value = qualification.handler_phone
    elif source == "qualification":
        value = getattr(qualification, field_name, "")
    else:
        return ""

    if value is None:
        return ""
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, date | datetime):
        return value.isoformat()
    return str(value)


def generate_excel(
    qualifications: list[QualificationInfo],
    ports: list[PortInfo],
    export_group: ExportGroup,
    group_by_field: str | None = None,
    qual_images: dict[uuid.UUID, dict[str, bytes]] | None = None,
    port_images: dict[uuid.UUID, dict[str, bytes]] | None = None,
    allocated_sub_ports: dict[tuple[uuid.UUID, str], str] | None = None,
    auto_allocate_sub_ports: bool = False,
    export_overrides: dict[str, dict[str, str]] | None = None,
    template_fill_empty_only: bool = False,
) -> io.BytesIO:
    """Generate Excel bytes from qualification+port Cartesian product.

    qual_images: {qual_id: {field_name: image_bytes}} for cell-embedded images.
    port_images: {port_id: {field_name: image_bytes}} for cell-embedded images.
    field_name is the logical name (e.g. "cert_image").

    auto_allocate_sub_ports: 为 True 时只输出主端口行，子端口号取 allocated_sub_ports
    中按 (qualification_id, main_port_number) 分配的结果。
    """
    qual_images = qual_images or {}
    port_images = port_images or {}
    allocated_sub_ports = allocated_sub_ports or {}
    export_overrides = export_overrides or {}
    fm = field_map()
    img_field_names = {f.name for f in REGISTRY if f.source.startswith("image")}
    wb = Workbook()
    ws = wb.active
    ws.title = "报备导出"

    # Header style
    header_font = Font(bold=True, color="FFFFFF", size=11)
    header_fill = PatternFill(
        start_color="4472C4", end_color="4472C4", fill_type="solid"
    )
    header_alignment = Alignment(horizontal="center", vertical="center")
    thin_border = Border(
        left=Side(style="thin"),
        right=Side(style="thin"),
        top=Side(style="thin"),
        bottom=Side(style="thin"),
    )

    sorted_fields = sorted(export_group.fields, key=lambda f: f.sort_order)
    col_names = [f.field_name for f in sorted_fields if f.field_name in fm]
    if any(values.get("port_type") for values in export_overrides.values()) and "port_type" not in col_names:
        col_names.append("port_type")
    if any(values.get("usage_category") for values in export_overrides.values()) and "usage_category" not in col_names:
        col_names.append("usage_category")
    for name in ("specific_usage", "sms_template_content"):
        if any(values.get(name) for values in export_overrides.values()) and name not in col_names:
            col_names.append(name)
    fm["usage_category"] = "用途类别"

    # Build column index for image fields
    img_col_map: dict[str, int] = {}
    for col_idx, field_name in enumerate(col_names, 1):
        if field_name in img_field_names:
            img_col_map[field_name] = col_idx

    # Write headers
    for col_idx, field_name in enumerate(col_names, 1):
        cell = ws.cell(row=1, column=col_idx, value=fm[field_name])
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = header_alignment
        cell.border = thin_border

    # Build rows: Cartesian product (auto 模式下仅主端口行，附带分配的子端口号)
    rows: list[tuple[QualificationInfo, PortInfo | None, str | None]]
    if auto_allocate_sub_ports:
        main_port_dict: dict[str, PortInfo] = {}
        for p in ports:
            if not p.sub_port_number and p.main_port_number not in main_port_dict:
                main_port_dict[p.main_port_number] = p
        rows = [
            (q, main_port_dict[mpn], allocated_sub_ports.get((q.id, mpn), ""))
            for q in qualifications
            for mpn in main_port_dict
        ]
    elif not ports:
        rows = [(q, None, None) for q in qualifications]
    else:
        rows = [(q, p, None) for q in qualifications for p in ports]

    # Sort by group_by_field if specified
    if group_by_field:
        rows.sort(key=lambda r: get_field_value(r[0], r[1], group_by_field, r[2]))

    # Write data rows, inserting blank separator between groups
    row_idx = 2
    prev_group_value: str | None = None
    cell_images: dict[str, bytes] = {}

    for q, p, allocated_sub in rows:
        if group_by_field:
            current_value = get_field_value(q, p, group_by_field, allocated_sub)
            if prev_group_value is not None and current_value != prev_group_value:
                for col_idx in range(1, len(col_names) + 1):
                    cell = ws.cell(row=row_idx, column=col_idx, value="")
                    cell.border = thin_border
                row_idx += 1
            prev_group_value = current_value

        for col_idx, field_name in enumerate(col_names, 1):
            override = export_overrides.get(p.carrier, {}) if p else {}
            original = get_field_value(q, p, field_name, allocated_sub)
            replacement = override.get(field_name)
            value = original if field_name == "sms_template_content" and template_fill_empty_only and original.strip() else replacement or original
            if field_name in img_col_map:
                value = ""
            cell = ws.cell(row=row_idx, column=col_idx, value=value)
            cell.border = thin_border

        # Collect images for this row from qualification/port attachments.
        for field_name, col_idx in img_col_map.items():
            image_bytes = None
            source = field_source(field_name)
            if source == "image_qualification":
                image_bytes = qual_images.get(q.id, {}).get(field_name)
            elif source == "image_port" and p is not None:
                image_bytes = port_images.get(p.id, {}).get(field_name)
            if image_bytes:
                cell = ws.cell(row=row_idx, column=col_idx)
                cell.value = None
                cell.border = thin_border
                cell_images[cell.coordinate] = image_bytes

        row_idx += 1

    # Auto-fit column widths
    for col_idx in range(1, len(col_names) + 1):
        max_width = 0
        for row in ws.iter_rows(min_col=col_idx, max_col=col_idx, values_only=True):
            for cell_value in row:
                if cell_value:
                    max_width = max(max_width, len(str(cell_value)))
        letter = ws.cell(row=1, column=col_idx).column_letter
        ws.column_dimensions[letter].width = min(max_width + 4, 50)

    image_streams = _embed_cell_images(ws, cell_images)
    output = io.BytesIO()
    wb.save(output)
    xlsx_bytes = output.getvalue()
    image_streams.clear()

    output = io.BytesIO(xlsx_bytes)
    output.seek(0)
    return output


def generate_export_file(
    qualifications: list[QualificationInfo],
    ports: list[PortInfo],
    export_group: ExportGroup,
    group_by_field: str | None = None,
    qual_images: dict[uuid.UUID, dict[str, bytes]] | None = None,
    port_images: dict[uuid.UUID, dict[str, bytes]] | None = None,
    allocated_sub_ports: dict[tuple[uuid.UUID, str], str] | None = None,
    auto_allocate_sub_ports: bool = False,
    export_overrides: dict[str, dict[str, str]] | None = None,
    template_fill_empty_only: bool = False,
) -> tuple[bytes, str]:
    export_ports = [port for port in ports if not port.sub_port_number] if auto_allocate_sub_ports else ports

    def workbook(port_subset: list[PortInfo]) -> bytes:
        return generate_excel(
            qualifications,
            port_subset,
            export_group,
            group_by_field=group_by_field,
            qual_images=qual_images,
            port_images=port_images,
            allocated_sub_ports=allocated_sub_ports,
            auto_allocate_sub_ports=auto_allocate_sub_ports,
            export_overrides=export_overrides,
            template_fill_empty_only=template_fill_empty_only,
        ).read()

    if len(export_ports) <= 1:
        return workbook(export_ports), "xlsx"

    archive_bytes = io.BytesIO()
    with zipfile.ZipFile(archive_bytes, "w", zipfile.ZIP_DEFLATED) as archive:
        for index, port in enumerate(export_ports, 1):
            port_label = re.sub(r'[^\w\u4e00-\u9fff-]', '_', port.main_port_number)
            filename = f"{index:02d}-{port_label}-{port.id}.xlsx"
            data = workbook([port])
            archive.writestr(filename, data)
    return archive_bytes.getvalue(), "zip"


def _embed_cell_images(ws, cell_images: dict[str, bytes]) -> list[io.BytesIO]:
    """Embed image bytes as normal xlsx drawing images anchored to cells."""
    from openpyxl.drawing.image import Image as XLImage
    from PIL import Image as PILImage

    streams: list[io.BytesIO] = []
    max_width_px = 120
    max_height_px = 80

    for cell_ref, image_bytes in cell_images.items():
        stream = io.BytesIO(image_bytes)
        try:
            image = XLImage(stream)
            if image.format not in ("gif", "jpeg", "png"):
                with PILImage.open(stream) as source:
                    converted = io.BytesIO()
                    mode = "RGBA" if "A" in source.getbands() else "RGB"
                    source.convert(mode).save(converted, format="PNG")
                stream = converted
                image = XLImage(stream)
        except Exception:
            continue

        width = image.width or max_width_px
        height = image.height or max_height_px
        scale = min(max_width_px / width, max_height_px / height)
        image.width = max(1, int(width * scale))
        image.height = max(1, int(height * scale))

        ws.add_image(image, cell_ref)
        streams.append(stream)

        cell = ws[cell_ref]
        current_height = ws.row_dimensions[cell.row].height or 15
        ws.row_dimensions[cell.row].height = max(
            current_height, image.height * 0.75 + 6
        )

        column = ws.column_dimensions[cell.column_letter]
        current_width = column.width or 0
        column.width = max(current_width, min(max(image.width / 7 + 2, 14), 24))

    return streams


# 中文字段名 → 逻辑字段名（导出图片列）映射
_CN_TO_LOGICAL_IMG = {
    "单位证件图片": "cert_image",
    "责任人身份证正面": "responsible_id_front",
    "责任人身份证反面": "responsible_id_back",
    "法人身份证正面": "handler_id_front",
    "法人身份证反面": "handler_id_back",
    "授权书图片": "auth_image",
    "签名举证附件": "signature_proof",
    "引流号码举证附件": "diversion_number_proof",
    "引流链接举证": "diversion_link_proof",
    "商标唯一性举证": "trademark_uniqueness_proof",
    "其他证明图片": "other_proof",
    "经办人现场照片": "handler_scene_photo",
    "signature_proof_image": "signature_proof",
    "diversion_proof_image": "diversion_number_proof",
    "diversion_link_proof_image": "diversion_link_proof",
    "trademark_uniqueness_proof_image": "trademark_uniqueness_proof",
    "other_proof_image": "other_proof",
    "handler_photo": "handler_scene_photo",
}

_LOGICAL_IMG_FIELDS = {f.name for f in REGISTRY if f.source.startswith("image")}
_ATTACHMENT_COL_RE = re.compile(r"(?:^|_)col(\d+)", re.IGNORECASE)
_QUALIFICATION_IMAGE_COL_TO_LOGICAL = {
    4: "cert_image",
    10: "responsible_id_front",
    11: "responsible_id_back",
    17: "handler_scene_photo",
    22: "handler_id_front",
    23: "handler_id_back",
    39: "trademark_uniqueness_proof",
    40: "other_proof",
    45: "signature_proof",
    46: "diversion_number_proof",
    47: "diversion_link_proof",
}
_PORT_IMAGE_COL_TO_LOGICAL = {
    26: "auth_image",
}


def _attachment_logical_image_field(
    field_name: str | None,
    original_name: str,
    column_fallback: dict[int, str],
) -> str | None:
    if field_name in _LOGICAL_IMG_FIELDS:
        return field_name

    logical = _CN_TO_LOGICAL_IMG.get(field_name or "")
    if logical:
        return logical

    match = _ATTACHMENT_COL_RE.search(original_name)
    if match:
        return column_fallback.get(int(match.group(1)))

    return None


def _load_entity_images(
    session,
    entity_type: str,
    objects: list[QualificationInfo] | list[PortInfo],
    column_fallback: dict[int, str],
) -> dict[uuid.UUID, dict[str, bytes]]:
    """Load image attachments for selected entities (failures do not block export)."""
    from app.crud.file_attachment import get_file_attachments_by_entity

    entity_images: dict[uuid.UUID, dict[str, bytes]] = {}
    try:
        storage = get_storage()
        for obj in objects:
            attachments = get_file_attachments_by_entity(
                session=session, entity_type=entity_type, entity_id=obj.id
            )
            img_map: dict[str, bytes] = {}
            for att in attachments:
                logical = _attachment_logical_image_field(
                    att.field_name,
                    att.original_name,
                    column_fallback,
                )
                if logical and att.stored_path:
                    try:
                        raw = storage.download(att.stored_path)
                        img_map[logical] = raw
                    except Exception:
                        pass
            if img_map:
                entity_images[obj.id] = img_map
    except Exception:
        pass  # Image loading failure should not block export
    return entity_images


def _load_qualification_images(
    session, qualifications: list[QualificationInfo]
) -> dict[uuid.UUID, dict[str, bytes]]:
    return _load_entity_images(
        session,
        "qualification_info",
        qualifications,
        _QUALIFICATION_IMAGE_COL_TO_LOGICAL,
    )


def _load_port_images(
    session, ports: list[PortInfo]
) -> dict[uuid.UUID, dict[str, bytes]]:
    return _load_entity_images(
        session,
        "port_info",
        ports,
        _PORT_IMAGE_COL_TO_LOGICAL,
    )


def _get_operator_name(session, operator_id: uuid.UUID) -> str:
    user = session.get(User, operator_id)
    return user.full_name or user.username if user else "未知"


def _task_to_public(session, task) -> FilingTaskPublic:
    return FilingTaskPublic(
        id=task.id,
        task_name=task.task_name,
        library=task.library,
        qualification_count=task.qualification_count,
        port_count=task.port_count,
        export_group_name=task.export_group_name or "未知",
        group_by_field=task.group_by_field,
        file_size=task.file_size,
        operator_name=_get_operator_name(session, task.operator_id),
        created_at=task.created_at,
    )


def _parse_uuid_list(values: list[str]) -> list[uuid.UUID]:
    result: list[uuid.UUID] = []
    for value in values:
        try:
            result.append(uuid.UUID(str(value)))
        except (TypeError, ValueError):
            continue
    return result


def _qualification_summaries(
    session, qualification_ids: list[str]
) -> list[FilingTaskQualificationSummary]:
    ids = _parse_uuid_list(qualification_ids)
    if not ids:
        return []
    items = session.exec(
        select(QualificationInfo).where(QualificationInfo.id.in_(ids))  # type: ignore[attr-defined]
    ).all()
    by_id = {item.id: item for item in items}
    return [
        FilingTaskQualificationSummary(
            id=item.id,
            enterprise_name=item.enterprise_name,
            sms_signature=item.sms_signature,
            cert_number=item.cert_number,
        )
        for item_id in ids
        if (item := by_id.get(item_id)) is not None
    ]


def _port_summaries(session, port_ids: list[str]) -> list[FilingTaskPortSummary]:
    ids = _parse_uuid_list(port_ids)
    if not ids:
        return []
    items = session.exec(
        select(PortInfo).where(PortInfo.id.in_(ids))  # type: ignore[attr-defined]
    ).all()
    by_id = {item.id: item for item in items}
    return [
        FilingTaskPortSummary(
            id=item.id,
            carrier=item.carrier,
            main_port_number=item.main_port_number,
            sub_port_number=item.sub_port_number,
            enterprise_name=item.enterprise_name,
            port_type=item.port_type,
        )
        for item_id in ids
        if (item := by_id.get(item_id)) is not None
    ]


def _task_to_detail(session, task) -> FilingTaskDetail:
    public = _task_to_public(session, task)
    download_url = (
        f"/api/v1/filing-tasks/{task.id}/download" if task.file_path else None
    )

    return FilingTaskDetail(
        id=public.id,
        task_name=public.task_name,
        library=public.library,
        qualification_count=public.qualification_count,
        port_count=public.port_count,
        export_group_name=public.export_group_name,
        group_by_field=public.group_by_field,
        file_size=public.file_size,
        operator_name=public.operator_name,
        created_at=public.created_at,
        qualification_ids=task.qualification_ids,
        port_ids=task.port_ids,
        qualifications=_qualification_summaries(session, task.qualification_ids),
        ports=_port_summaries(session, task.port_ids),
        file_path=task.file_path,
        download_url=download_url,
    )


@router.get("/fill-options", dependencies=[read_perm], response_model=list[FilingFillOption])
def list_fill_options(session: SessionDep) -> Any:
    return session.exec(select(FilingFillOption).order_by(FilingFillOption.field_name, FilingFillOption.value)).all()


@router.post("/fill-options", dependencies=[write_perm], response_model=FilingFillOption)
def create_fill_option(session: SessionDep, body: FilingFillOptionInput) -> Any:
    if body.field_name not in FILL_OPTION_FIELDS or not body.value.strip():
        raise HTTPException(status_code=400, detail="填充选项无效")
    option = FilingFillOption(field_name=body.field_name, value=body.value.strip())
    session.add(option)
    session.commit()
    session.refresh(option)
    return option


@router.patch("/fill-options/{option_id}", dependencies=[write_perm], response_model=FilingFillOption)
def update_fill_option(session: SessionDep, option_id: uuid.UUID, body: FilingFillOptionInput) -> Any:
    option = session.get(FilingFillOption, option_id)
    if not option:
        raise HTTPException(status_code=404, detail="填充选项不存在")
    if body.field_name not in FILL_OPTION_FIELDS or not body.value.strip():
        raise HTTPException(status_code=400, detail="填充选项无效")
    option.field_name, option.value = body.field_name, body.value.strip()
    session.add(option)
    session.commit()
    session.refresh(option)
    return option


@router.delete("/fill-options/{option_id}", dependencies=[write_perm])
def delete_fill_option(session: SessionDep, option_id: uuid.UUID) -> Any:
    option = session.get(FilingFillOption, option_id)
    if not option:
        raise HTTPException(status_code=404, detail="填充选项不存在")
    session.delete(option)
    session.commit()
    return {"message": "填充选项已删除"}


@router.get("/sub-port-availability", dependencies=[read_perm])
def check_sub_port_availability(
    session: SessionDep,
    main_port_numbers: str = Query(...),
    range_start: int = Query(...),
    range_end: int = Query(...),
    mode: str = Query("random"),
) -> dict:
    from app.crud.filing_sub_port_usage import count_used_in_range

    result = {}
    for mpn in main_port_numbers.split(","):
        mpn = mpn.strip()
        if not mpn:
            continue
        if mode == "fixed_suffix":
            # 固定后缀模式不依赖范围：prefix 从 0 起递增，按 0-999999 统计已占用
            used = count_used_in_range(session, mpn, 0, 999999)
            result[mpn] = {
                "used": used,
                "total": 1_000_000,
                "available": max(0, 1_000_000 - used),
            }
        else:
            total = range_end - range_start + 1
            used = count_used_in_range(session, mpn, range_start, range_end)
            result[mpn] = {
                "used": used,
                "total": total,
                "available": max(0, total - used),
            }
    return result


@router.get("", dependencies=[read_perm], response_model=FilingTasksPublic)
@router.get(
    "/",
    dependencies=[read_perm],
    include_in_schema=False,
    response_model=FilingTasksPublic,
)
def read_tasks(
    session: SessionDep,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    start_date: date | None = None,
    end_date: date | None = None,
    keyword: str | None = None,
    main_port_number: str | None = None,
    sub_port_number: str | None = None,
) -> Any:
    skip = (page - 1) * page_size
    items, total = list_filing_tasks(
        session=session,
        skip=skip,
        limit=page_size,
        start_date=start_date,
        end_date=end_date,
        keyword=keyword,
        main_port_number=main_port_number,
        sub_port_number=sub_port_number,
    )
    data = [_task_to_public(session, t) for t in items]
    return FilingTasksPublic(data=data, total=total, page=page, page_size=page_size)


@router.get("/{id}", dependencies=[read_perm], response_model=FilingTaskDetail)
def read_task(*, session: SessionDep, id: uuid.UUID) -> Any:
    task = get_filing_task(session=session, id=id)
    if not task:
        raise HTTPException(status_code=404, detail="报备任务不存在")
    return _task_to_detail(session, task)


@router.post("", dependencies=[write_perm], response_model=FilingTaskDetail)
@router.post(
    "/",
    dependencies=[write_perm],
    include_in_schema=False,
    response_model=FilingTaskDetail,
)
def create_task(
    *,
    session: SessionDep,
    create: FilingTaskCreate,
    current_user: CurrentUser,
    request: Request,
) -> Any:
    # 1. Validate export group exists
    export_group = get_export_group(session=session, id=create.export_group_id)
    if not export_group:
        raise HTTPException(status_code=404, detail="导出字段组不存在")

    # 2. Load qualifications by IDs
    if not create.qualification_ids:
        raise HTTPException(status_code=400, detail="至少选择一个资质")

    qual_id_strs = [str(qid) for qid in create.qualification_ids]

    qualifications = list(
        session.exec(
            select(QualificationInfo).where(
                QualificationInfo.id.in_(create.qualification_ids),
                QualificationInfo.library == create.library,
                QualificationInfo.archived == False,  # noqa: E712
            )  # type: ignore
        ).all()
    )
    if len(qualifications) != len(set(create.qualification_ids)):
        raise HTTPException(status_code=400, detail="所选资质与资质库不一致或不存在")
    qualifications_by_id = {q.id: q for q in qualifications}
    qualifications = [
        qualifications_by_id[qid]
        for qid in create.qualification_ids
        if qid in qualifications_by_id
    ]

    qualification_only = create.allocation_mode == "qualification_only"

    # 3. Load ports by explicit IDs
    if not create.port_ids and not qualification_only:
        raise HTTPException(status_code=400, detail="至少选择一个端口")

    selected_ports: list[PortInfo] = []
    if create.port_ids and not qualification_only:
        selected_ports = list(
            session.exec(
                select(PortInfo).where(PortInfo.id.in_(create.port_ids))  # type: ignore
            ).all()
        )
        if len(selected_ports) != len(create.port_ids):
            raise HTTPException(status_code=400, detail="部分端口ID无效")
    selected_port_ids = [p.id for p in selected_ports]
    if any(carrier not in {p.carrier for p in selected_ports} for carrier in create.export_overrides):
        raise HTTPException(status_code=400, detail="导出填充的运营商不在已选端口中")

    # 4. Create task record first (so we have an ID)
    task = crud_create_filing_task(
        session=session,
        create=create,
        operator_id=current_user.id,
        export_group_name=export_group.name,
    )

    # 5. Load image attachments for selected qualifications and ports
    qual_images = _load_qualification_images(session, qualifications)
    port_images = _load_port_images(session, selected_ports)

    # 5.5 自动分配子端口号（可选）
    allocated_sub_ports: dict[tuple[uuid.UUID, str], str] = {}
    auto_allocate = create.auto_allocate_sub_ports and not qualification_only

    if auto_allocate:
        try:
            try:
                mode = AllocationMode(create.allocation_mode or "random")
            except ValueError:
                raise HTTPException(
                    status_code=400,
                    detail=f"不支持的分配模式: {create.allocation_mode}",
                )
            range_start = create.sub_port_range_start
            range_end = create.sub_port_range_end
            if mode == AllocationMode.fixed_suffix:
                # 固定后缀模式不使用范围参数
                range_start = range_start or 0
                range_end = range_end or 0
            else:
                if not (range_start and range_end):
                    raise HTTPException(
                        status_code=400, detail="自动分配子端口时必须提供范围"
                    )
                if range_start > range_end:
                    raise HTTPException(
                        status_code=400, detail="子端口范围起始必须 ≤ 结束"
                    )
                if mode == AllocationMode.random:
                    if range_end - range_start + 1 > MAX_RANGE_SIZE:
                        raise HTTPException(
                            status_code=400,
                            detail="子端口范围过大（最多 100 万个号码）",
                        )
                    # 固定 6 位格式（与默认值 100001 及规范一致），防止不同位数范围产生重复号码
                    if not (
                        100000 <= range_start <= 999999
                        and 100000 <= range_end <= 999999
                    ):
                        raise HTTPException(
                            status_code=400,
                            detail="子端口范围必须是6位数字（100000-999999）",
                        )

            main_ports = [p for p in selected_ports if not p.sub_port_number]
            if not main_ports:
                raise HTTPException(
                    status_code=400,
                    detail="未找到主端口行（sub_port_number 为空的端口记录）",
                )
            main_port_numbers = sorted({p.main_port_number for p in main_ports})

            allocation = allocate_sub_ports(
                session=session,
                main_port_numbers=main_port_numbers,
                range_start=range_start,
                range_end=range_end,
                qualifications=qualifications,
                operator_id=current_user.id,
                filing_task_id=task.id,
                mode=mode,
                fixed_suffix=create.fixed_suffix,
            )
            for mpn, pairs in allocation.items():
                for qual, num in pairs:
                    allocated_sub_ports[(qual.id, mpn)] = num
        except HTTPException:
            # 分配失败时清理已创建的报备任务记录
            delete_filing_task(session=session, db_obj=task)
            raise

    # 6. Generate Excel
    try:
        file_data, extension = generate_export_file(
            qualifications=qualifications,
            ports=selected_ports,
            export_group=export_group,
            group_by_field=create.group_by_field,
            qual_images=qual_images,
            port_images=port_images,
            allocated_sub_ports=allocated_sub_ports,
            auto_allocate_sub_ports=auto_allocate,
            export_overrides=create.export_overrides,
            template_fill_empty_only=create.template_fill_empty_only,
        )
    except Exception as e:
        # 任务失败未产出文件：释放本任务已分配的子端口占用，避免永久烧号
        delete_usages_by_task(session=session, filing_task_id=task.id)
        delete_filing_task(session=session, db_obj=task)
        raise HTTPException(status_code=500, detail=f"生成Excel失败: {e}")

    # 6. Upload to storage
    file_key = f"filing-exports/{task.id}.{extension}"
    try:
        storage = get_storage()
        storage.upload(
            key=file_key,
            data=file_data,
            content_type="application/zip" if extension == "zip" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    except Exception as e:
        # 任务失败未产出文件：释放本任务已分配的子端口占用，避免永久烧号
        delete_usages_by_task(session=session, filing_task_id=task.id)
        delete_filing_task(session=session, db_obj=task)
        raise HTTPException(status_code=500, detail=f"文件上传失败: {e}")

    # 7. Update task record with final values
    task.qualification_ids = qual_id_strs
    task.port_ids = [str(pid) for pid in selected_port_ids]
    task.port_count = len(selected_ports)
    task.qualification_count = len(qualifications)
    task.file_path = file_key
    task.file_size = len(file_data)
    session.add(task)
    session.commit()
    session.refresh(task)

    log_operation(
        session=session,
        user=current_user,
        user_ip=request.client.host if request.client else "",
        module="filing_tasks",
        action="create",
        target=task.task_name,
        detail=f"资质:{task.qualification_count} 端口:{task.port_count}",
    )
    return _task_to_detail(session, task)


@router.delete("/{id}", dependencies=[write_perm])
def delete_task(
    *, session: SessionDep, id: uuid.UUID, current_user: CurrentUser, request: Request
) -> Message:
    task = get_filing_task(session=session, id=id)
    if not task:
        raise HTTPException(status_code=404, detail="报备任务不存在")

    # Delete MinIO file if exists
    if task.file_path:
        try:
            storage = get_storage()
            storage.delete(task.file_path)
        except Exception:
            pass  # File may already be gone

    target = task.task_name
    delete_filing_task(session=session, db_obj=task)
    log_operation(
        session=session,
        user=current_user,
        user_ip=request.client.host if request.client else "",
        module="filing_tasks",
        action="delete",
        target=target,
    )
    return Message(message="报备任务删除成功")


@router.post("/batch-delete", dependencies=[write_perm])
def batch_delete_tasks(
    *,
    session: SessionDep,
    body: FilingTaskBatchDelete,
    current_user: CurrentUser,
    request: Request,
) -> Any:
    deleted_count = 0
    storage = get_storage()
    for task_id in body.ids:
        task = get_filing_task(session=session, id=task_id)
        if not task:
            continue
        if task.file_path:
            try:
                storage.delete(task.file_path)
            except Exception:
                pass
        target = task.task_name
        delete_filing_task(session=session, db_obj=task)
        log_operation(
            session=session,
            user=current_user,
            user_ip=request.client.host if request.client else "",
            module="filing_tasks",
            action="batch_delete",
            target=target,
        )
        deleted_count += 1
    return {"deleted_count": deleted_count}


@router.get("/{id}/download", dependencies=[export_perm])
def download_filing_task(*, session: SessionDep, id: uuid.UUID) -> Any:
    task = get_filing_task(session=session, id=id)
    if not task:
        raise HTTPException(status_code=404, detail="报备任务不存在")
    if not task.file_path:
        raise HTTPException(
            status_code=404, detail={"reason": "文件尚未生成", "can_retry": True}
        )
    try:
        storage = get_storage()
        if not storage.exists(task.file_path):
            raise HTTPException(
                status_code=404,
                detail={"reason": "文件已过期或已被删除", "can_retry": True},
            )
        data = storage.download(task.file_path)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=503, detail={"reason": f"存储服务异常: {e}", "can_retry": True}
        )
    extension = "zip" if task.file_path.endswith(".zip") else "xlsx"
    return StreamingResponse(
        io.BytesIO(data),
        media_type="application/zip" if extension == "zip" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(task.task_name or 'export')}.{extension}"
        },
    )


@router.post("/{id}/regenerate", dependencies=[write_perm])
def regenerate_filing_task(
    *, session: SessionDep, id: uuid.UUID, current_user: CurrentUser, request: Request
) -> Any:
    task = get_filing_task(session=session, id=id)
    if not task:
        raise HTTPException(status_code=404, detail="报备任务不存在")

    # Re-run generate_excel with the same task parameters
    qualifications = list(
        session.exec(
            select(QualificationInfo).where(
                QualificationInfo.id.in_([uuid.UUID(x) for x in task.qualification_ids])
            )  # type: ignore
        ).all()
    )
    ports = list(
        session.exec(
            select(PortInfo).where(
                PortInfo.id.in_([uuid.UUID(x) for x in task.port_ids])
            )  # type: ignore
        ).all()
    )
    if not task.export_group_id:
        raise HTTPException(status_code=400, detail="导出字段组已被删除，无法重新生成")
    export_group = get_export_group(session=session, id=task.export_group_id)
    if not export_group:
        raise HTTPException(status_code=400, detail="导出字段组已被删除，无法重新生成")

    # 还原子端口自动分配结果（存在占用记录即原任务使用了自动分配）
    usages = list_usages_by_task(session=session, filing_task_id=task.id)
    allocated_sub_ports: dict[tuple[uuid.UUID, str], str] = {}
    for usage in usages:
        if usage.qualification_id:
            allocated_sub_ports[(usage.qualification_id, usage.main_port_number)] = (
                usage.port_number
            )

    qual_images = _load_qualification_images(session, qualifications)
    port_images = _load_port_images(session, ports)

    file_data, extension = generate_export_file(
        qualifications,
        ports,
        export_group,
        group_by_field=task.group_by_field,
        qual_images=qual_images,
        port_images=port_images,
        allocated_sub_ports=allocated_sub_ports,
        auto_allocate_sub_ports=bool(usages),
        export_overrides=task.export_overrides,
        template_fill_empty_only=task.template_fill_empty_only,
    )
    storage = get_storage()
    old_file_path = task.file_path
    file_path = f"filing-exports/{task.id}.{extension}"
    storage.upload(
        key=file_path,
        data=file_data,
        content_type="application/zip" if extension == "zip" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )

    if old_file_path and old_file_path != file_path:
        try:
            storage.delete(old_file_path)
        except Exception:
            pass  # 新文件已保存，旧文件清理失败不影响报备任务

    task.file_path = file_path
    task.file_size = len(file_data)
    session.add(task)
    session.commit()

    log_operation(
        session=session,
        user=current_user,
        user_ip=request.client.host if request.client else "",
        module="filing_tasks",
        action="regenerate",
        target=task.task_name,
    )
    return {"message": "文件已重新生成", "task_id": str(task.id)}
