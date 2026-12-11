"""Regression tests for filing task export — all selected fields must appear in Excel."""

import hashlib
import uuid
import zipfile
from collections.abc import Generator
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook
from PIL import Image as PILImage
from sqlmodel import Session, delete

from app.core.config import settings
from app.core.db import engine
from app.models import FileAttachment, FilingSubPortUsage, FilingTask
from app.services.export_field_registry import REGISTRY


@pytest.fixture(scope="module", autouse=True)
def _cleanup_filing_tasks() -> Generator[None, None, None]:
    yield
    with Session(engine) as session:
        # 占用记录引用 user（operator_id），须先清理，否则 session 级 user 清理会违反外键
        session.execute(delete(FilingSubPortUsage))
        session.execute(delete(FilingTask))
        session.commit()


def _create_qualification(client, headers, name):
    r = client.post(
        f"{settings.API_V1_STR}/qualifications",
        headers=headers,
        json={
            "enterprise_name": name,
            "sms_signature": "签名X",
            "signature_type": "自营签名",
            "specific_usage": "用户登录",
            "diversion_number": "13800000000",
            "link_address": "https://example.com",
            "legal_representative_cert_type": "身份证",
            "legal_representative_cert_number": "110101199001011234",
            "legal_representative_cert_address": "北京市朝阳区",
        },
    )
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _create_port(client, headers, main_port_number, carrier="中国移动"):
    r = client.post(
        f"{settings.API_V1_STR}/port-info",
        headers=headers,
        json={
            "carrier": carrier,
            "main_port_number": main_port_number,
            "enterprise_name": "测试企业",
            "group_code": "G001",
            "carrier_room": "机房A",
            "enterprise_room": "机房B",
            "port_type": "普通短信端口",
            "operation_type": "新增",
            "authorization_letter": "授字001",
        },
    )
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _create_export_group_all_fields(client, headers, name):
    fields = [
        {"field_name": f.name, "field_label": f.label, "sort_order": i}
        for i, f in enumerate(REGISTRY, 1)
    ]
    r = client.post(
        f"{settings.API_V1_STR}/export-groups",
        headers=headers,
        json={"name": name, "fields": fields},
    )
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _create_export_group(client, headers, name):
    r = client.post(
        f"{settings.API_V1_STR}/export-groups",
        headers=headers,
        json={
            "name": name,
            "fields": [
                {
                    "field_name": "main_port_number",
                    "field_label": "主端口号",
                    "sort_order": 1,
                },
            ],
        },
    )
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _png_bytes(color: str) -> bytes:
    image = PILImage.new("RGB", (20, 20), color=color)
    buf = BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


def test_embed_webp_image_can_save_excel() -> None:
    from app.api.routes.filing_tasks import _embed_cell_images

    source = BytesIO()
    PILImage.new("RGB", (20, 20), color="red").save(source, format="WEBP")
    workbook = Workbook()
    streams = _embed_cell_images(workbook.active, {"A2": source.getvalue()})
    output = BytesIO()
    workbook.save(output)

    with zipfile.ZipFile(output) as archive:
        media = [name for name in archive.namelist() if name.startswith("xl/media/")]
        assert len(media) == 1
        assert media[0].endswith(".png")
        with PILImage.open(BytesIO(archive.read(media[0]))) as image:
            assert image.format == "PNG"
    assert streams


def test_export_overrides_fill_and_survive_regeneration(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    qual_id = _create_qualification(client, superuser_token_headers, "分类填充企业")
    port_id = _create_port(client, superuser_token_headers, "10698分类")
    telecom_port_id = _create_port(client, superuser_token_headers, "10698电信分类", "中国电信")
    group_id = _create_export_group(client, superuser_token_headers, "分类填充组")
    r = client.post(
        f"{settings.API_V1_STR}/filing-tasks",
        headers=superuser_token_headers,
        json={
            "qualification_ids": [qual_id],
            "port_ids": [port_id, telecom_port_id],
            "export_group_id": group_id,
            "export_overrides": {
                "中国移动": {"port_type": "营销短信", "usage_category": "业务提醒", "specific_usage": "验证码、通知、订单信息", "sms_template_content": "您的订单号***已受理"},
                "中国电信": {"port_type": "5G消息端口", "usage_category": "服务通知"},
            },
        },
    )
    assert r.status_code == 200, r.text
    task_id = r.json()["id"]
    for _ in range(2):
        download = client.get(
            f"{settings.API_V1_STR}/filing-tasks/{task_id}/download",
            headers=superuser_token_headers,
        )
        assert download.status_code == 200, download.text
        assert download.headers["content-type"] == "application/zip"
        with zipfile.ZipFile(BytesIO(download.content)) as archive:
            assert len(archive.namelist()) == 2
            sheets = [load_workbook(BytesIO(archive.read(name))).active for name in archive.namelist()]
            rows = {}
            for ws in sheets:
                headers = [cell.value for cell in ws[1]]
                assert ws.max_row == 2
                port = ws.cell(2, headers.index("主端口号") + 1).value
                rows[port] = {header: ws.cell(2, index + 1).value for index, header in enumerate(headers)}
            assert set(rows) == {"10698分类", "10698电信分类"}
            assert rows["10698分类"]["端口类型"] == "营销短信"
            assert rows["10698电信分类"]["端口类型"] == "5G消息端口"
            assert rows["10698分类"]["用途类别"] == "业务提醒"
            assert rows["10698电信分类"]["用途类别"] == "服务通知"
            assert rows["10698分类"]["具体用途"] == "验证码、通知、订单信息"
            assert rows["10698分类"]["短信模板内容"] == "您的订单号***已受理"
        if _ == 0:
            regenerated = client.post(
                f"{settings.API_V1_STR}/filing-tasks/{task_id}/regenerate",
                headers=superuser_token_headers,
            )
            assert regenerated.status_code == 200, regenerated.text


def test_template_override_fills_only_empty_original_values(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    marker = uuid.uuid4().hex[:8]
    ids: list[str] = []
    for template in ("已审核模板", None, "   "):
        created = client.post(
            f"{settings.API_V1_STR}/qualifications",
            headers=superuser_token_headers,
            json={"enterprise_name": f"模板企业-{marker}-{len(ids)}", "sms_template_content": template},
        )
        assert created.status_code == 200
        ids.append(created.json()["id"])
    port_id = _create_port(client, superuser_token_headers, f"1069模板{marker}")
    group = client.post(
        f"{settings.API_V1_STR}/export-groups",
        headers=superuser_token_headers,
        json={"name": f"模板字段组-{marker}", "fields": [
            {"field_name": "sms_template_content", "field_label": "短信模板内容", "sort_order": 0},
        ]},
    )
    assert group.status_code == 200
    task = client.post(
        f"{settings.API_V1_STR}/filing-tasks",
        headers=superuser_token_headers,
        json={"qualification_ids": ids, "port_ids": [port_id],
              "export_group_id": group.json()["id"],
              "export_overrides": {"中国移动": {"sms_template_content": "备用模板"}},
              "template_fill_empty_only": True},
    )
    assert task.status_code == 200, task.text
    download = client.get(
        f"{settings.API_V1_STR}/filing-tasks/{task.json()['id']}/download",
        headers=superuser_token_headers,
    )
    assert download.status_code == 200
    ws = load_workbook(BytesIO(download.content)).active
    assert [ws.cell(row, 1).value for row in (2, 3, 4)] == ["已审核模板", "备用模板", "备用模板"]


def test_filing_fill_options_can_be_managed(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    marker = uuid.uuid4().hex[:8]
    endpoint = f"{settings.API_V1_STR}/filing-tasks/fill-options"
    created = client.post(endpoint, headers=superuser_token_headers,
                          json={"field_name": "specific_usage", "value": f"通知-{marker}"})
    assert created.status_code == 200, created.text
    option_id = created.json()["id"]
    listed = client.get(endpoint, headers=superuser_token_headers)
    assert any(item["id"] == option_id for item in listed.json())
    updated = client.patch(f"{endpoint}/{option_id}", headers=superuser_token_headers,
                           json={"field_name": "specific_usage", "value": f"订单-{marker}"})
    assert updated.status_code == 200
    assert updated.json()["value"] == f"订单-{marker}"
    deleted = client.delete(f"{endpoint}/{option_id}", headers=superuser_token_headers)
    assert deleted.status_code == 200


def test_filing_task_rejects_qualification_from_other_library(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    marker = uuid.uuid4().hex[:8]
    backup = client.post(
        f"{settings.API_V1_STR}/qualifications", headers=superuser_token_headers,
        json={"enterprise_name": f"备用报备-{marker}", "library": "backup"},
    )
    assert backup.status_code == 200
    group_id = _create_export_group(client, superuser_token_headers, f"备用报备组-{marker}")
    payload = {"qualification_ids": [backup.json()["id"]], "port_ids": [],
               "export_group_id": group_id, "allocation_mode": "qualification_only"}
    rejected = client.post(f"{settings.API_V1_STR}/filing-tasks", headers=superuser_token_headers,
                           json={**payload, "library": "primary"})
    assert rejected.status_code == 400
    allowed = client.post(f"{settings.API_V1_STR}/filing-tasks", headers=superuser_token_headers,
                          json={**payload, "library": "backup"})
    assert allowed.status_code == 200, allowed.text
    assert allowed.json()["library"] == "backup"


def test_export_includes_all_registry_fields(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    qual_id = _create_qualification(client, superuser_token_headers, "全字段企业")
    port_id = _create_port(client, superuser_token_headers, "10698全部")
    group_id = _create_export_group_all_fields(
        client, superuser_token_headers, "全字段组"
    )

    r = client.post(
        f"{settings.API_V1_STR}/filing-tasks",
        headers=superuser_token_headers,
        json={
            "qualification_ids": [qual_id],
            "port_ids": [port_id],
            "export_group_id": group_id,
        },
    )
    assert r.status_code == 200, r.text
    task_id = r.json()["id"]

    r = client.get(
        f"{settings.API_V1_STR}/filing-tasks/{task_id}/download",
        headers=superuser_token_headers,
    )
    assert r.status_code == 200

    wb = load_workbook(BytesIO(r.content))
    ws = wb.active
    header_row = [c.value for c in ws[1]]

    expected_labels = {f.label for f in REGISTRY}
    actual_labels = set(header_row)
    missing = expected_labels - actual_labels
    assert not missing, f"导出缺失列: {missing}"


def test_filing_task_download_embeds_qualification_and_port_images(
    client: TestClient, superuser_token_headers: dict[str, str], monkeypatch
) -> None:
    from app.api.routes import filing_tasks

    qual_id = _create_qualification(client, superuser_token_headers, "图片导出企业")
    port_id = _create_port(client, superuser_token_headers, "10698IMG")
    qual_png = _png_bytes("red")
    port_webp_buffer = BytesIO()
    PILImage.new("RGB", (20, 20), color="blue").save(port_webp_buffer, format="WEBP")
    port_webp = port_webp_buffer.getvalue()

    class _MemoryStorage:
        def __init__(self) -> None:
            self.files = {
                "qualification-cert.png": qual_png,
                "port-auth.webp": port_webp,
            }

        def upload(self, key, data, content_type):
            self.files[key] = data
            return key

        def download(self, key):
            return self.files[key]

        def exists(self, key):
            return key in self.files

        def delete(self, key):
            self.files.pop(key, None)

    storage = _MemoryStorage()
    monkeypatch.setattr(filing_tasks, "get_storage", lambda: storage)

    with Session(engine) as session:
        session.add_all(
            [
                FileAttachment(
                    original_name="image_row1_col4.png",
                    stored_path="qualification-cert.png",
                    file_size=len(qual_png),
                    mime_type="image/png",
                    md5_hash=hashlib.md5(qual_png).hexdigest(),
                    entity_type="qualification_info",
                    entity_id=uuid.UUID(qual_id),
                    field_name=None,
                ),
                FileAttachment(
                    original_name="auth.webp",
                    stored_path="port-auth.webp",
                    file_size=len(port_webp),
                    mime_type="image/webp",
                    md5_hash=hashlib.md5(port_webp).hexdigest(),
                    entity_type="port_info",
                    entity_id=uuid.UUID(port_id),
                    field_name="授权书图片",
                ),
            ]
        )
        session.commit()

    r = client.post(
        f"{settings.API_V1_STR}/export-groups",
        headers=superuser_token_headers,
        json={
            "name": "图片导出组",
            "fields": [
                {
                    "field_name": "cert_image",
                    "field_label": "单位证件图片",
                    "sort_order": 1,
                },
                {
                    "field_name": "auth_image",
                    "field_label": "授权书图片",
                    "sort_order": 2,
                },
            ],
        },
    )
    assert r.status_code == 200, r.text
    group_id = r.json()["id"]

    r = client.post(
        f"{settings.API_V1_STR}/filing-tasks",
        headers=superuser_token_headers,
        json={
            "qualification_ids": [qual_id],
            "port_ids": [port_id],
            "export_group_id": group_id,
        },
    )
    assert r.status_code == 200, r.text
    task_id = r.json()["id"]

    r = client.get(
        f"{settings.API_V1_STR}/filing-tasks/{task_id}/download",
        headers=superuser_token_headers,
    )
    assert r.status_code == 200

    with zipfile.ZipFile(BytesIO(r.content)) as zf:
        media_files = [name for name in zf.namelist() if name.startswith("xl/media/")]
        drawing_files = [
            name for name in zf.namelist() if name.startswith("xl/drawings/")
        ]
    assert len(media_files) >= 2
    assert all(name.endswith(".png") for name in media_files)
    assert drawing_files


def test_filing_task_image_columns_are_blank_when_attachment_missing(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    qual_id = _create_qualification(client, superuser_token_headers, "无图片企业")
    port_id = _create_port(client, superuser_token_headers, "10698NOIMG")

    r = client.post(
        f"{settings.API_V1_STR}/export-groups",
        headers=superuser_token_headers,
        json={
            "name": "无图片字段组",
            "fields": [
                {"field_name": "cert_image", "field_label": "单位证件图片", "sort_order": 1},
                {"field_name": "auth_image", "field_label": "授权书图片", "sort_order": 2},
            ],
        },
    )
    assert r.status_code == 200, r.text
    group_id = r.json()["id"]

    r = client.post(
        f"{settings.API_V1_STR}/filing-tasks",
        headers=superuser_token_headers,
        json={
            "qualification_ids": [qual_id],
            "port_ids": [port_id],
            "export_group_id": group_id,
        },
    )
    assert r.status_code == 200, r.text
    task_id = r.json()["id"]

    r = client.get(
        f"{settings.API_V1_STR}/filing-tasks/{task_id}/download",
        headers=superuser_token_headers,
    )
    assert r.status_code == 200

    wb = load_workbook(BytesIO(r.content))
    ws = wb.active
    assert ws.cell(row=2, column=1).value is None
    assert ws.cell(row=2, column=2).value is None


def test_create_filing_task_with_auto_sub_ports(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    """自动分配模式下，导出含随机生成的子端口号"""
    qual_id = _create_qualification(client, superuser_token_headers, "自动分配企业")
    # 主端口行（sub_port_number 为空）
    port_id = _create_port(client, superuser_token_headers, "10698AUTO")

    # 仅勾选主端口号、子端口号两列的字段组
    r = client.post(
        f"{settings.API_V1_STR}/export-groups",
        headers=superuser_token_headers,
        json={
            "name": "子端口导出组",
            "fields": [
                {
                    "field_name": "main_port_number",
                    "field_label": "主端口号",
                    "sort_order": 1,
                },
                {
                    "field_name": "sub_port_number",
                    "field_label": "子端口号",
                    "sort_order": 2,
                },
            ],
        },
    )
    group_id = r.json()["id"]

    r = client.post(
        f"{settings.API_V1_STR}/filing-tasks",
        headers=superuser_token_headers,
        json={
            "qualification_ids": [qual_id],
            "port_ids": [port_id],
            "export_group_id": group_id,
            "auto_allocate_sub_ports": True,
            "sub_port_range_start": 300001,
            "sub_port_range_end": 300100,
        },
    )
    assert r.status_code == 200, r.text
    task_id = r.json()["id"]

    r = client.get(
        f"{settings.API_V1_STR}/filing-tasks/{task_id}/download",
        headers=superuser_token_headers,
    )
    wb = load_workbook(BytesIO(r.content))
    ws = wb.active
    # 第 2 行第 2 列是子端口号
    sub_port_value = ws.cell(row=2, column=2).value
    assert sub_port_value is not None
    assert str(sub_port_value).startswith("3000")  # 在范围内


def test_create_filing_task_range_exhausted_409(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    """范围耗尽时 409"""
    qual_id = _create_qualification(client, superuser_token_headers, "范围耗尽企业")
    # 创建 2 个资质，但范围只够 1 个
    qual_id_2 = _create_qualification(client, superuser_token_headers, "范围耗尽企业2")
    port_id = _create_port(client, superuser_token_headers, "10698EXH")

    r = client.post(
        f"{settings.API_V1_STR}/export-groups",
        headers=superuser_token_headers,
        json={
            "name": "耗尽组",
            "fields": [
                {
                    "field_name": "main_port_number",
                    "field_label": "主端口号",
                    "sort_order": 1,
                },
            ],
        },
    )
    group_id = r.json()["id"]

    r = client.post(
        f"{settings.API_V1_STR}/filing-tasks",
        headers=superuser_token_headers,
        json={
            "qualification_ids": [qual_id, qual_id_2],
            "port_ids": [port_id],
            "export_group_id": group_id,
            "auto_allocate_sub_ports": True,
            "sub_port_range_start": 400001,
            "sub_port_range_end": 400001,  # 只 1 个号码，需要 2 个
        },
    )
    assert r.status_code == 409
    assert "10698EXH" in r.json()["detail"]


def test_auto_sub_ports_range_too_large_rejected(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    """范围超过 100 万 → 400"""
    qual_id = _create_qualification(client, superuser_token_headers, "范围过大企业")
    port_id = _create_port(client, superuser_token_headers, "10698TOOBIG")
    group_id = _create_export_group_all_fields(
        client, superuser_token_headers, "范围过大组"
    )

    r = client.post(
        f"{settings.API_V1_STR}/filing-tasks",
        headers=superuser_token_headers,
        json={
            "qualification_ids": [qual_id],
            "port_ids": [port_id],
            "export_group_id": group_id,
            "auto_allocate_sub_ports": True,
            "sub_port_range_start": 100000,
            "sub_port_range_end": 2000000,
        },
    )
    assert r.status_code == 400
    assert "范围过大" in r.json()["detail"]


def test_auto_sub_ports_non_6digit_rejected(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    """范围不是 6 位数字 → 400"""
    qual_id = _create_qualification(client, superuser_token_headers, "非6位企业")
    port_id = _create_port(client, superuser_token_headers, "10698NOT6")
    group_id = _create_export_group_all_fields(
        client, superuser_token_headers, "非6位组"
    )

    r = client.post(
        f"{settings.API_V1_STR}/filing-tasks",
        headers=superuser_token_headers,
        json={
            "qualification_ids": [qual_id],
            "port_ids": [port_id],
            "export_group_id": group_id,
            "auto_allocate_sub_ports": True,
            "sub_port_range_start": 10,
            "sub_port_range_end": 99,
        },
    )
    assert r.status_code == 400
    assert "6位" in r.json()["detail"]


def test_failed_upload_releases_sub_ports(
    client: TestClient, superuser_token_headers: dict[str, str], monkeypatch
) -> None:
    """文件上传失败时，已分配的子端口占用被释放，不残留"""
    from sqlmodel import select

    from app.core.db import engine
    from app.models import FilingSubPortUsage

    qual_id = _create_qualification(client, superuser_token_headers, "上传失败企业")
    port_id = _create_port(client, superuser_token_headers, "10698UPLFAIL")

    r = client.post(
        f"{settings.API_V1_STR}/export-groups",
        headers=superuser_token_headers,
        json={
            "name": "上传失败组",
            "fields": [
                {
                    "field_name": "main_port_number",
                    "field_label": "主端口号",
                    "sort_order": 1,
                },
                {
                    "field_name": "sub_port_number",
                    "field_label": "子端口号",
                    "sort_order": 2,
                },
            ],
        },
    )
    group_id = r.json()["id"]

    from app.api.routes import filing_tasks

    class _FailingStorage:
        def download(self, path):
            raise RuntimeError("storage down")

        def upload(self, key, data, content_type):
            raise RuntimeError("storage down")

        def delete(self, path):
            pass

    monkeypatch.setattr(filing_tasks, "get_storage", lambda: _FailingStorage())

    r = client.post(
        f"{settings.API_V1_STR}/filing-tasks",
        headers=superuser_token_headers,
        json={
            "qualification_ids": [qual_id],
            "port_ids": [port_id],
            "export_group_id": group_id,
            "auto_allocate_sub_ports": True,
            "sub_port_range_start": 600001,
            "sub_port_range_end": 600100,
        },
    )
    assert r.status_code == 500

    # 失败路径不残留占用记录
    with Session(engine) as session:
        stmt = select(FilingSubPortUsage).where(
            FilingSubPortUsage.main_port_number == "10698UPLFAIL"
        )
        usages = list(session.exec(stmt).all())
        assert len(usages) == 0


def test_delete_filing_task_keeps_usage(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    """删除报备任务后，占用记录仍存在"""
    from sqlmodel import Session, select

    from app.core.db import engine
    from app.models import FilingSubPortUsage

    qual_id = _create_qualification(client, superuser_token_headers, "保留占用企业")
    port_id = _create_port(client, superuser_token_headers, "10698KEEP")

    r = client.post(
        f"{settings.API_V1_STR}/export-groups",
        headers=superuser_token_headers,
        json={
            "name": "保留组",
            "fields": [
                {
                    "field_name": "main_port_number",
                    "field_label": "主端口号",
                    "sort_order": 1,
                },
                {
                    "field_name": "sub_port_number",
                    "field_label": "子端口号",
                    "sort_order": 2,
                },
            ],
        },
    )
    group_id = r.json()["id"]

    r = client.post(
        f"{settings.API_V1_STR}/filing-tasks",
        headers=superuser_token_headers,
        json={
            "qualification_ids": [qual_id],
            "port_ids": [port_id],
            "export_group_id": group_id,
            "auto_allocate_sub_ports": True,
            "sub_port_range_start": 500001,
            "sub_port_range_end": 500100,
        },
    )
    task_id = r.json()["id"]

    # 删除报备任务
    r = client.delete(
        f"{settings.API_V1_STR}/filing-tasks/{task_id}",
        headers=superuser_token_headers,
    )
    assert r.status_code == 200

    # 占用记录仍在，filing_task_id 变 None
    with Session(engine) as session:
        stmt = select(FilingSubPortUsage).where(
            FilingSubPortUsage.main_port_number == "10698KEEP"
        )
        usages = list(session.exec(stmt).all())
        assert len(usages) >= 1
        for u in usages:
            assert u.filing_task_id is None


def test_sub_port_availability(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    """子端口可用性查询：已占用的号码计入 used，available = total - used"""
    from sqlmodel import select

    from app.core.db import engine
    from app.models import FilingSubPortUsage, User

    # 先插入 2 条占用记录，确保 used > 0
    with Session(engine) as session:
        operator = session.exec(
            select(User).where(User.email == settings.FIRST_SUPERUSER)
        ).first()
        assert operator is not None
        session.add_all(
            [
                FilingSubPortUsage(
                    main_port_number="10698AVAIL",
                    port_number="100003",
                    operator_id=operator.id,
                ),
                FilingSubPortUsage(
                    main_port_number="10698AVAIL",
                    port_number="100005",
                    operator_id=operator.id,
                ),
            ]
        )
        session.commit()

    r = client.get(
        f"{settings.API_V1_STR}/filing-tasks/sub-port-availability",
        headers=superuser_token_headers,
        params={
            "main_port_numbers": "10698AVAIL",
            "range_start": 100001,
            "range_end": 100010,
        },
    )
    assert r.status_code == 200
    data = r.json()
    assert "10698AVAIL" in data
    info = data["10698AVAIL"]
    assert info["total"] == 10
    assert info["used"] == 2
    assert info["available"] == 8
    assert info["available"] + info["used"] == info["total"]


def test_search_filing_tasks_by_operator_name(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    """关键词应匹配操作人姓名"""
    qual_id = _create_qualification(client, superuser_token_headers, "搜索企业")
    port_id = _create_port(client, superuser_token_headers, "10698SCH")
    group_id = _create_export_group(client, superuser_token_headers, "搜索字段组")

    r = client.post(
        f"{settings.API_V1_STR}/filing-tasks",
        headers=superuser_token_headers,
        json={
            "qualification_ids": [qual_id],
            "port_ids": [port_id],
            "export_group_id": group_id,
        },
    )
    assert r.status_code == 200

    # 用操作人（admin用户）的部分名称搜索
    r = client.get(
        f"{settings.API_V1_STR}/filing-tasks",
        headers=superuser_token_headers,
        params={"keyword": "admin"},
    )
    assert r.status_code == 200
    assert r.json()["total"] >= 1


def test_create_filing_task_with_custom_name(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    qual_id = _create_qualification(client, superuser_token_headers, "自定义名企业")
    port_id = _create_port(client, superuser_token_headers, "10698CSTM")
    group_id = _create_export_group(client, superuser_token_headers, "自定义名组")

    r = client.post(
        f"{settings.API_V1_STR}/filing-tasks",
        headers=superuser_token_headers,
        json={
            "qualification_ids": [qual_id],
            "port_ids": [port_id],
            "export_group_id": group_id,
            "task_name": "我的自定义任务名",
        },
    )
    assert r.status_code == 200
    assert r.json()["task_name"] == "我的自定义任务名"
