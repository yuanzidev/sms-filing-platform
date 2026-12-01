# 报备平台优化 10.0 实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 落地客户《报备平台优化10.0》的 5 条需求：导出按导入顺序、创建任务不再误报失败、表格导入批量删除资质、重导入按「证件号码 + 签名」整行替换、资质级别操作指引。

**Architecture:** 后端 FastAPI + SQLModel，所有 DB 访问经 `app/crud/`；前端 React + TanStack Query + ShadcnUI。需求 1/4 改导入路由与匹配排序；需求 3 照搬子端口库「导入删除清单」的 parse/delete 两步模式；需求 2 只改前端超时。

**Tech Stack:** Python 3 / FastAPI / SQLModel / Alembic / openpyxl / pytest；TypeScript / React / axios / TanStack Query / ShadcnUI。

## Global Constraints

- 后端命令在 `backend/` 下执行：`uv run pytest`、`uv run ruff check .`、`uv run mypy .`、`uv run alembic ...`
- 前端命令在 `frontend/` 下执行：`pnpm run lint`、`pnpm run build`
- 数据库访问必须经 `app/crud/` 层，路由里不直接写 SQL（现有路由已有 `select` 用法，沿用）
- 修改模型后必须有 Alembic 迁移，迁移文件放在 `backend/app/alembic/versions/`
- 提交信息中文、 conventional 前缀（feat/fix/docs），不加任何 AI 署名
- 只改任务要求的代码，不顺手重构或调整无关代码、注释、格式
- 本地 Postgres 可用且当前处于 `ab10cd20ef30 (head)`，`uv run alembic current` 可验证

## 文件结构

| 文件 | 职责 | 任务 |
|---|---|---|
| `frontend/src/lib/api/filing-tasks.ts` | 创建任务接口，加 5 分钟超时 | 1 |
| `frontend/src/features/filing-management/create.tsx` | 创建任务失败时显示后端 detail | 1 |
| `backend/app/models/qualification_info.py` | `QualificationInfo` 新增 `import_row_no` | 2 |
| `backend/app/alembic/versions/b7c8d9e0f1a2_add_import_row_no.py` | 迁移：新增可空整数列 | 2 |
| `backend/app/api/routes/qualifications.py` | 导入写行号；身份键替换；删除模板 / parse-delete / delete 接口；模板 v3 与说明 | 2, 4, 5, 6 |
| `backend/app/crud/qualification.py` | 按签名匹配改为按导入顺序返回 | 3 |
| `backend/app/tests/api/routes/test_qualifications.py` | 全部后端测试 | 2–6 |
| `frontend/src/lib/api/qualifications.ts` | 新增 parse-delete / delete / 删除模板 三个调用与类型 | 7 |
| `frontend/src/features/qualifications/components/import-delete-dialog.tsx` | 导入删除弹窗（上传 → 预览 → 二次确认 → 删除） | 7 |
| `frontend/src/features/qualifications/index.tsx` | 「导入删除」入口按钮与弹窗挂载 | 7 |
| `docs/资质级别操作指引.md` | 客户操作指引 | 5 |

---

### Task 1: 创建任务超时与错误提示（需求 2）

**Files:**
- Modify: `frontend/src/lib/api/filing-tasks.ts:44-49`
- Modify: `frontend/src/features/filing-management/create.tsx:525`

**Interfaces:**
- Consumes: 现有 `FILE_DOWNLOAD_TIMEOUT`（`filing-tasks.ts:8`）
- Produces: 无（仅前端行为变化）

- [ ] **Step 1: 给创建接口加超时**

在 `frontend/src/lib/api/filing-tasks.ts` 中，把 `createFilingTask` 改为：

```ts
/**
 * 创建报备任务
 */
export const createFilingTask = async (
  data: CreateFilingTaskRequest
): Promise<FilingTask> => {
  // 后端同步生成 Excel 并上传，耗时可能超过全局 10 秒超时；超时会导致前端误报失败而后端已成功。
  const response = await api.post('/api/v1/filing-tasks', data, {
    timeout: FILE_DOWNLOAD_TIMEOUT,
  })
  return response.data
}
```

- [ ] **Step 2: 失败时展示后端 detail**

在 `frontend/src/features/filing-management/create.tsx` 的 `handleCreate` 中，把 `onError: () => toast.error('创建报备任务失败')` 改为：

```ts
        onError: (err) => {
          const detail = (err as { response?: { data?: { detail?: unknown } } })
            ?.response?.data?.detail
          toast.error(
            typeof detail === 'string' && detail ? detail : '创建报备任务失败'
          )
        },
```

- [ ] **Step 3: 验证**

Run: `cd frontend && pnpm run lint && pnpm run build`
Expected: lint 无错误；`tsc -b && vite build` 成功。

- [ ] **Step 4: Commit**

```bash
git add frontend/src/lib/api/filing-tasks.ts frontend/src/features/filing-management/create.tsx
git commit -m "fix(filing): 创建任务接口延长超时并展示后端错误详情"
```

---

### Task 2: 新增 `import_row_no` 列并在导入时写入（需求 1 前半）

**Files:**
- Modify: `backend/app/models/qualification_info.py:71-76`
- Create: `backend/app/alembic/versions/b7c8d9e0f1a2_add_import_row_no.py`
- Modify: `backend/app/api/routes/qualifications.py:600-619`（Phase 2 循环）
- Test: `backend/app/tests/api/routes/test_qualifications.py`

**Interfaces:**
- Produces: `QualificationInfo.import_row_no: int | None`；导入后新记录与被覆盖记录的 `import_row_no` 等于其在 Excel 中的行号

- [ ] **Step 1: 写失败测试**

在 `backend/app/tests/api/routes/test_qualifications.py` 末尾追加：

```python
def test_import_records_row_number(client: TestClient, superuser_token_headers: dict[str, str]) -> None:
    marker = _unique_marker()
    signature = f"行号签名{marker}"
    response = client.post(
        f"{settings.API_V1_STR}/qualifications/import",
        headers=superuser_token_headers,
        files={"file": ("rows.xlsx", _build_xlsx(
            ["企业名称", "短信签名", "资质级别"],
            [
                [f"行号企业A{marker}", signature, "P0"],
                [f"行号企业B{marker}", signature, "P1"],
            ],
        ))},
    )
    assert response.status_code == 200, response.text
    with Session(engine) as session:
        rows = session.exec(
            select(QualificationInfo).where(QualificationInfo.sms_signature == signature)
        ).all()
    assert {r.enterprise_name: r.import_row_no for r in rows} == {
        f"行号企业A{marker}": 2,
        f"行号企业B{marker}": 3,
    }
```

- [ ] **Step 2: 运行确认失败**

Run: `cd backend && uv run pytest app/tests/api/routes/test_qualifications.py::test_import_records_row_number -q`
Expected: FAIL，`AttributeError: 'QualificationInfo' object has no attribute 'import_row_no'`

- [ ] **Step 3: 模型加字段**

在 `backend/app/models/qualification_info.py` 的 `QualificationInfo` 类末尾加一行：

```python
class QualificationInfo(QualificationInfoBase, table=True):
    __tablename__ = "qualification_info"
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)
    archived: bool = Field(default=False, index=True)
    import_row_no: int | None = Field(default=None)
```

- [ ] **Step 4: 写迁移并执行**

创建 `backend/app/alembic/versions/b7c8d9e0f1a2_add_import_row_no.py`：

```python
"""资质记录新增导入行号，用于按导入顺序导出。"""

from alembic import op
import sqlalchemy as sa

revision = "b7c8d9e0f1a2"
down_revision = "ab10cd20ef30"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("qualification_info", sa.Column("import_row_no", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("qualification_info", "import_row_no")
```

Run: `cd backend && uv run alembic upgrade head && uv run alembic current`
Expected: `INFO [alembic.runtime.migration] Running upgrade ab10cd20ef30 -> b7c8d9e0f1a2`，随后显示 `b7c8d9e0f1a2 (head)`

- [ ] **Step 5: 导入时写入行号**

在 `backend/app/api/routes/qualifications.py` 的 Phase 2 循环（`for obj, row_idx in zip(objects, data_row_indices, strict=True):`）中，在 `key = _qualification_dedup_key(obj)` 之前加一行，并在 `if existing is not None:` 分支里 `existing.updated_at = imported_at` 之后加一行。改完后该段为：

```python
        for obj, row_idx in zip(objects, data_row_indices, strict=True):
            obj.import_row_no = row_idx
            key = _qualification_dedup_key(obj)
            if key in seen_keys:
                skipped_rows.append(row_idx)
                continue
            seen_keys.add(key)
            existing = existing_by_library[obj.library].get(key)
            if existing is None and library == "backup" and obj.library == "primary":
                existing = existing_by_library["backup"].get(key)
                if existing is not None:
                    existing.library = "primary"
                    auto_promoted_count += 1
            if existing is not None:
                if obj.qualification_levels:
                    existing.qualification_levels = obj.qualification_levels
                existing.created_at = imported_at
                existing.updated_at = imported_at
                existing.import_row_no = row_idx
                session.add(existing)
                updated_rows.append(row_idx)
                continue
```

- [ ] **Step 6: 运行测试确认通过**

Run: `cd backend && uv run pytest app/tests/api/routes/test_qualifications.py -q`
Expected: 全部 PASS（含新测试）

- [ ] **Step 7: Commit**

```bash
git add backend/app/models/qualification_info.py backend/app/alembic/versions/b7c8d9e0f1a2_add_import_row_no.py backend/app/api/routes/qualifications.py backend/app/tests/api/routes/test_qualifications.py
git commit -m "feat(qualification): 记录导入行号"
```

---

### Task 3: 按签名匹配结果改为导入顺序（需求 1 后半）

**Files:**
- Modify: `backend/app/crud/qualification.py:176-188`
- Test: `backend/app/tests/api/routes/test_qualifications.py`

**Interfaces:**
- Consumes: `QualificationInfo.import_row_no`（Task 2）
- Produces: `get_qualifications_by_signatures` 返回 `(results, unmatched)`，`results` 按 `created_at` 升序、同时间按 `import_row_no` 升序

- [ ] **Step 1: 写失败测试**

追加到测试文件末尾：

```python
def test_batch_by_signatures_preserves_import_order(client: TestClient, superuser_token_headers: dict[str, str]) -> None:
    marker = _unique_marker()
    imported_at = datetime(2026, 10, 10, 8, 0, 0, tzinfo=timezone.utc)
    sig_a, sig_b = f"顺序甲{marker}", f"顺序乙{marker}"
    with Session(engine) as session:
        for name, signature, row_no in (
            (f"第三行{marker}", sig_b, 4),
            (f"第一行{marker}", sig_a, 2),
            (f"第二行{marker}", sig_b, 3),
            (f"第四行{marker}", sig_a, 5),
        ):
            session.add(QualificationInfo(
                enterprise_name=name,
                sms_signature=signature,
                created_at=imported_at,
                updated_at=imported_at,
                import_row_no=row_no,
            ))
        session.commit()

    r = client.post(
        f"{settings.API_V1_STR}/qualifications/batch-by-signatures",
        headers=superuser_token_headers,
        json={"signatures": [sig_a, sig_b], "import_datetime": "2026-10-10T16:00:00"},
    )
    assert r.status_code == 200, r.text
    names = [item["enterprise_name"] for item in r.json()["matched_qualifications"]]
    assert names == [f"第一行{marker}", f"第二行{marker}", f"第三行{marker}", f"第四行{marker}"]
```

说明：`import_datetime` 为本地时间（测试环境为 UTC+8），`16:00:00` 本地 = `08:00:00` UTC，与 `imported_at` 一致；现有测试 `test_batch_by_signatures_filters_by_import_minute` 采用同样换算。

- [ ] **Step 2: 运行确认失败**

Run: `cd backend && uv run pytest app/tests/api/routes/test_qualifications.py::test_batch_by_signatures_preserves_import_order -q`
Expected: FAIL，返回顺序为按签名分组（`第一行、第四行、第二行、第三行` 之类），不等于期望

- [ ] **Step 3: 改排序**

把 `backend/app/crud/qualification.py` 中 `get_qualifications_by_signatures` 的结尾：

```python
    results = session.exec(query.order_by(QualificationInfo.created_at.desc())).all()
    results_by_signature: dict[str, list[QualificationInfo]] = {}
    for item in results:
        if item.sms_signature:
            results_by_signature.setdefault(item.sms_signature, []).append(item)
    ordered_results = [
        item
        for signature in dict.fromkeys(signatures)
        for item in results_by_signature.get(signature, [])
    ]
    matched_sigs = set(results_by_signature)
    unmatched = [s for s in signatures if s not in matched_sigs]
    return ordered_results, unmatched
```

替换为：

```python
    # 按导入顺序返回（同一次导入的记录时间相同，以导入行号定序），不再按签名分组。
    results = session.exec(
        query.order_by(QualificationInfo.created_at.asc(), QualificationInfo.import_row_no.asc())
    ).all()
    matched_sigs = {item.sms_signature for item in results if item.sms_signature}
    unmatched = [s for s in signatures if s not in matched_sigs]
    return list(results), unmatched
```

注意：`unmatched` 保留原始签名的重复项（现有测试 `test_batch_by_signatures_deduplicates_matched_qualifications` 期望 `[missing, missing]`），不要去重。

- [ ] **Step 4: 运行测试确认通过**

Run: `cd backend && uv run pytest app/tests/api/routes/test_qualifications.py -q`
Expected: 全部 PASS

- [ ] **Step 5: Commit**

```bash
git add backend/app/crud/qualification.py backend/app/tests/api/routes/test_qualifications.py
git commit -m "fix(qualification): 按签名匹配改为按导入顺序返回"
```

---

### Task 4: 导入按「证件号码 + 签名」整行替换（需求 4）

**Files:**
- Modify: `backend/app/api/routes/qualifications.py:284-307`（删除 `_QUALIFICATION_DEDUP_FIELDS`）、`:335-336`（键函数）、`:612-619`（Phase 2 覆盖分支）
- Test: `backend/app/tests/api/routes/test_qualifications.py`

**Interfaces:**
- Produces: `_qualification_identity_key(obj: QualificationInfo) -> tuple[str, str]`，被 `_load_existing_qualifications` 与 Phase 2 使用
- 行为：同库内 `(证件号码 or 企业名称, 签名)` 相同即视为同一条，用新行覆盖 `QualificationInfoBase` 除 `library`、`signature_series_names` 外的全部字段；新行 `qualification_levels` 为空时保留原级别；`created_at/updated_at` 更新为本次导入时间

- [ ] **Step 1: 写失败测试**

追加到测试文件末尾（两个测试）：

```python
def test_import_same_identity_replaces_whole_row_and_refreshes_time(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    marker = _unique_marker()
    endpoint = f"{settings.API_V1_STR}/qualifications/import"
    name, signature = f"替换企业{marker}", f"替换签名{marker}"
    cert = f"91110000{marker[:8].upper()}"
    fixed_time = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
    headers = ["企业名称", "单位证件号码", "短信签名", "签名类型/来源", "责任人手机号"]

    def upload(row: list) -> dict:
        response = client.post(
            endpoint,
            headers=superuser_token_headers,
            files={"file": ("replace.xlsx", _build_xlsx(headers, [row]))},
        )
        assert response.status_code == 200, response.text
        return response.json()

    assert upload([name, cert, signature, "", "13800000000"])["success_count"] == 1
    with Session(engine) as session:
        item = session.exec(select(QualificationInfo).where(QualificationInfo.sms_signature == signature)).one()
        item_id = item.id
        item.created_at = fixed_time
        session.add(item)
        session.commit()

    result = upload([name, cert, signature, "自营签名", "13900000000"])
    assert result["updated_count"] == 1
    assert result["success_count"] == 0
    with Session(engine) as session:
        items = session.exec(select(QualificationInfo).where(QualificationInfo.sms_signature == signature)).all()
    assert [i.id for i in items] == [item_id]
    assert items[0].signature_type == "自营签名"
    assert items[0].responsible_phone == "13900000000"
    assert items[0].created_at != fixed_time


def test_import_identity_falls_back_to_enterprise_name_without_cert(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    marker = _unique_marker()
    endpoint = f"{settings.API_V1_STR}/qualifications/import"
    name, signature = f"无证企业{marker}", f"无证签名{marker}"
    headers = ["企业名称", "短信签名", "责任人手机号"]

    def upload(phone: str) -> dict:
        response = client.post(
            endpoint,
            headers=superuser_token_headers,
            files={"file": ("nocert.xlsx", _build_xlsx(headers, [[name, signature, phone]]))},
        )
        assert response.status_code == 200, response.text
        return response.json()

    assert upload("13800000000")["success_count"] == 1
    assert upload("13900000000")["updated_count"] == 1
    with Session(engine) as session:
        items = session.exec(select(QualificationInfo).where(QualificationInfo.sms_signature == signature)).all()
    assert len(items) == 1
    assert items[0].responsible_phone == "13900000000"
```

说明：「资质级别留空保留原值」已由现有测试 `test_import_qualification_levels_and_update_existing` 第三次上传覆盖，无需新增。

- [ ] **Step 2: 运行确认失败**

Run: `cd backend && uv run pytest app/tests/api/routes/test_qualifications.py -k "replaces_whole_row or falls_back_to_enterprise_name" -q`
Expected: 两个测试 FAIL（当前签名类型 / 手机号不同即被当作新记录插入，查到 2 条）

- [ ] **Step 3: 替换身份键**

在 `backend/app/api/routes/qualifications.py` 中，删除整个 `_QUALIFICATION_DEDUP_FIELDS = [...]` 列表（284-307 行），并把 `_qualification_dedup_key` 改名为 `_qualification_identity_key`：

```python
def _qualification_identity_key(obj: QualificationInfo) -> tuple[str, str]:
    """同一条资质的判定依据：单位证件号码（为空时退回企业名称）+ 短信签名。"""
    identity = _dedup_value(obj.cert_number) or _dedup_value(obj.enterprise_name)
    return identity, _dedup_value(obj.sms_signature)
```

然后把文件内所有 `_qualification_dedup_key(` 调用改为 `_qualification_identity_key(`（`_load_existing_qualifications` 内 1 处、Phase 2 内 1 处）。

Run: `cd backend && grep -n "_qualification_dedup_key\|_QUALIFICATION_DEDUP_FIELDS" app/api/routes/qualifications.py app/crud/qualification.py app/tests`
Expected: 无输出（其他文件没有引用这些名字）

- [ ] **Step 4: 导入基类并整行覆盖**

(a) 该文件顶部未导入 `QualificationInfoBase`，在 `from app.models import (...)` 列表中 `QualificationInfo,` 之后加一行 `QualificationInfoBase,`。

(b) 把 Phase 2 的覆盖分支：

```python
            if existing is not None:
                if obj.qualification_levels:
                    existing.qualification_levels = obj.qualification_levels
                existing.created_at = imported_at
                existing.updated_at = imported_at
                existing.import_row_no = row_idx
                session.add(existing)
                updated_rows.append(row_idx)
                continue
```

替换为：

```python
            if existing is not None:
                kept_levels = existing.qualification_levels
                for field_name in QualificationInfoBase.model_fields:
                    if field_name not in ("library", "signature_series_names"):
                        setattr(existing, field_name, getattr(obj, field_name))
                if not obj.qualification_levels:
                    existing.qualification_levels = kept_levels
                existing.created_at = imported_at
                existing.updated_at = imported_at
                existing.import_row_no = row_idx
                session.add(existing)
                updated_rows.append(row_idx)
                continue
```

说明：`signature_series_names` 由签名系列规则派生，签名未变则不应清空；`library` 由升库逻辑单独处理。

- [ ] **Step 5: 运行测试确认通过**

Run: `cd backend && uv run pytest app/tests/api/routes/test_qualifications.py -q`
Expected: 全部 PASS（含现有升库、级别、重复导入测试）

- [ ] **Step 6: 质量检查**

Run: `cd backend && uv run ruff check app/api/routes/qualifications.py && uv run mypy app/api/routes/qualifications.py`
Expected: 无错误

- [ ] **Step 7: Commit**

```bash
git add backend/app/api/routes/qualifications.py backend/app/tests/api/routes/test_qualifications.py
git commit -m "feat(qualification): 导入按证件号码加签名判定同一条并整行覆盖"
```

---

### Task 5: 模板 v3、填写说明与操作指引（需求 5）

**Files:**
- Modify: `backend/app/api/routes/qualifications.py:254-279`
- Create: `docs/资质级别操作指引.md`
- Test: `backend/app/tests/api/routes/test_qualifications.py`

- [ ] **Step 1: 写失败测试**

追加到测试文件末尾：

```python
def test_template_v3_notes_describe_levels_and_identity_replace() -> None:
    from io import BytesIO

    from openpyxl import load_workbook

    r = client.get(f"{settings.API_V1_STR}/qualifications/template", headers=superuser_token_headers)
    assert r.status_code == 200
    assert "v3" in r.headers["content-disposition"]
    wb = load_workbook(BytesIO(r.content))
    notes = " ".join(str(c.value) for row in wb["填写说明"].iter_rows() for c in row if c.value)
    assert "P0、P1、P2" in notes
    assert "单位证件号码" in notes and "整行覆盖" in notes
```

注意：该测试需要 `client` 与 `superuser_token_headers` fixture，函数签名应写成：

```python
def test_template_v3_notes_describe_levels_and_identity_replace(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
```

- [ ] **Step 2: 运行确认失败**

Run: `cd backend && uv run pytest app/tests/api/routes/test_qualifications.py::test_template_v3_notes_describe_levels_and_identity_replace -q`
Expected: FAIL，`assert "v3" in ...` 不成立（当前为 `_v2`）

- [ ] **Step 3: 更新模板说明与文件名**

在 `download_qualification_template` 的 `notes` 列表末尾追加一条，并把文件名改为 v3：

```python
    notes = [
        "1. 请勿修改表头行（第一行）的列标题",
        "2. 每条数据填写一行，从第二行开始",
        "3. 图片列（单位证件图片、身份证正面/反面等）用于存放资质证明图片",
        "4. 插入方法：右键单元格 ->「插入图片」->「放置在单元格中」-> 选择图片文件",
        "5. 也可将图片直接拖入到图片列的单元格中",
        "6. 系统会自动提取每行单元格内嵌的图片，并与对应字段关联",
        "7. 支持的图片格式：PNG、JPEG、GIF、BMP、WEBP，单张不超过 10MB",
        "8. 法人证件类型/号码/地址：选填；运营商报备强依赖时再填",
        "9. 资质级别：选填，可填 P0、P1、P2；多个级别用顿号或逗号分隔。更新已有资质时请保留原行其他字段；填写级别会更新，留空则保留原级别",
        "10. 支持图片的列：单位证件图片、责任人身份证正面/反面、法人身份证正面/反面、签名举证附件、引流号码举证附件、引流链接举证、商标唯一性举证、其他证明图片、经办人现场照片；图片文件建议小于 10MB，支持 PNG、JPEG 格式",
        "11. 同一单位证件号码 + 短信签名视为同一条资质，重复导入会用新数据整行覆盖（导入时间更新为本次）；证件号码为空时按企业名称匹配",
    ]
```

```python
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote('资质导入模板_v3.xlsx')}"
```

- [ ] **Step 4: 运行测试确认通过**

Run: `cd backend && uv run pytest app/tests/api/routes/test_qualifications.py -q -k template`
Expected: 全部 PASS

- [ ] **Step 5: 写操作指引**

创建 `docs/资质级别操作指引.md`：

```markdown
# 资质级别操作指引

资质级别用于标记签名等级，取值 P0 / P1 / P2，可多选。平台提供两种设置方式。

## 方式一：通过导入模板设置（适合批量）

1. 进入「资质管理」，点击「下载模板」，获取最新版《资质导入模板_v3.xlsx》。旧版模板没有「资质级别」列，请重新下载。
2. 在「资质级别」列填写 P0、P1 或 P2，多个级别用顿号或逗号分隔，例如 `P0、P2`。
3. 点击「导入数据」上传。替换规则：
   - 单位证件号码 + 短信签名相同的记录视为同一条，会被新数据整行覆盖，导入时间更新为本次；
   - 「资质级别」填写时按填写值更新，留空则保留原级别；
   - 证件号码为空时按企业名称匹配。
4. 导入完成后可在列表中按「资质级别」筛选核对。

## 方式二：在列表中批量设置

1. 在「资质管理」列表勾选需要设置的资质。
2. 点击「设置级别 (N)」。
3. 勾选 P0 / P1 / P2 后确认，立即生效。
```

- [ ] **Step 6: Commit**

```bash
git add backend/app/api/routes/qualifications.py backend/app/tests/api/routes/test_qualifications.py docs/资质级别操作指引.md
git commit -m "docs(qualification): 模板升级 v3 并补充资质级别操作指引"
```

---

### Task 6: 表格导入批量删除后端接口（需求 3）

**Files:**
- Modify: `backend/app/api/routes/qualifications.py`（顶部 import；文件末尾新增辅助函数与 3 个接口）
- Test: `backend/app/tests/api/routes/test_qualifications.py`

**Interfaces:**
- Consumes: `delete_qualification`（已导入，软删除）、`log_operation`、`get_timezone`、`write_perm` / `import_perm`
- Produces:
  - `GET /api/v1/qualifications/delete-template` → xlsx，首行 `["短信签名", "开始时间", "结束时间"]`
  - `POST /api/v1/qualifications/import/parse-delete`（multipart `file`，`.xlsx`/`.csv`）→ `{total, matched_count, matched, unmatched}`
  - `POST /api/v1/qualifications/import/delete`（同上）→ 同结构加 `deleted_count`
  - `matched: [{row, signature, start, end, records: [{id, enterprise_name, library, created_at}]}]`
  - `unmatched: [{row, signature, start, end, reason}]`，reason ∈ 签名为空 / 时间格式无效 / 签名不存在 / 时间不符

- [ ] **Step 1: 写失败测试**

在测试文件顶部 import 中加入 `timedelta` 与 `OperationLog`：

```python
from datetime import datetime, timedelta, timezone
```

```python
from app.models import FilingSubPortUsage, OperationLog, QualificationInfo, User
```

追加到文件末尾：

```python
def _seed_import_delete_targets(marker: str) -> None:
    imported_at = datetime(2026, 5, 1, 2, 0, 0, tzinfo=timezone.utc)  # 本地 10:00:00
    with Session(engine) as session:
        for name, signature, created in (
            (f"删除命中{marker}", f"删除签名甲{marker}", imported_at),
            (f"删除他日{marker}", f"删除签名乙{marker}", imported_at - timedelta(days=1)),
        ):
            session.add(QualificationInfo(
                enterprise_name=name, sms_signature=signature, created_at=created, updated_at=created,
            ))
        session.commit()


def test_import_delete_template_has_signature_and_time_columns(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    from io import BytesIO

    from openpyxl import load_workbook

    r = client.get(f"{settings.API_V1_STR}/qualifications/delete-template", headers=superuser_token_headers)
    assert r.status_code == 200
    ws = load_workbook(BytesIO(r.content)).active
    assert [c.value for c in ws[1]] == ["短信签名", "开始时间", "结束时间"]


def test_parse_delete_list_reports_matched_and_unmatched_with_reasons(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    marker = _unique_marker()
    _seed_import_delete_targets(marker)
    lines = [
        "签名,开始时间,结束时间",
        f"删除签名甲{marker},2026-05-01 10:00:00,",
        f"删除签名乙{marker},2026-05-01,2026-05-02",
        f"不存在{marker},2026-05-01,",
        ",2026-05-01,",
    ]
    content = ("\ufeff" + "\n".join(lines)).encode("utf-8")
    r = client.post(
        f"{settings.API_V1_STR}/qualifications/import/parse-delete",
        headers=superuser_token_headers,
        files={"file": ("delete.csv", content)},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 4
    assert body["matched_count"] == 1
    assert body["matched"][0]["records"][0]["enterprise_name"] == f"删除命中{marker}"
    assert [u["reason"] for u in body["unmatched"]] == ["时间不符", "签名不存在", "签名为空"]


def test_delete_by_import_archives_records_and_logs(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    marker = _unique_marker()
    _seed_import_delete_targets(marker)
    r = client.post(
        f"{settings.API_V1_STR}/qualifications/import/delete",
        headers=superuser_token_headers,
        files={"file": ("delete.xlsx", _build_xlsx(
            ["签名", "开始时间"], [[f"删除签名甲{marker}", "2026-05-01"]],
        ))},
    )
    assert r.status_code == 200, r.text
    assert r.json()["deleted_count"] == 1
    with Session(engine) as session:
        item = session.exec(
            select(QualificationInfo).where(QualificationInfo.sms_signature == f"删除签名甲{marker}")
        ).one()
        assert item.archived is True
        log = session.exec(
            select(OperationLog).where(OperationLog.action == "import_batch_delete")
            .order_by(OperationLog.created_at.desc())
        ).first()
        assert log is not None
        assert "删除 1 条" in (log.detail or "")
```

说明：CSV 首行表头为「签名」而非「短信签名」，用于验证表头识别失败时按列位 0/1/2 兜底。

- [ ] **Step 2: 运行确认失败**

Run: `cd backend && uv run pytest app/tests/api/routes/test_qualifications.py -k "import_delete_template or parse_delete_list or delete_by_import" -q`
Expected: 3 个测试 FAIL（404 Not Found）

- [ ] **Step 3: 加 import**

在 `backend/app/api/routes/qualifications.py` 顶部的 `import io` 之前加：

```python
import csv
```

- [ ] **Step 4: 实现解析、匹配与接口**

在 `backend/app/api/routes/qualifications.py` 文件末尾（`delete_qualification_endpoint` 之后）追加：

```python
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
        raw_rows = [row for row in csv.reader(io.StringIO(content.decode("utf-8-sig")))]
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


def _resolve_delete_window(start_text: str, end_text: str) -> tuple[datetime, datetime] | None:
    """把开始/结束文本转为 UTC 窗口 [start, end)；结束为空时按开始精度取整秒或整天。"""
    start = _parse_delete_time(start_text)
    if start is None:
        return None
    local_tz = get_timezone()
    start_at, start_has_time = start
    start_utc = start_at.replace(tzinfo=start_at.tzinfo or local_tz).astimezone(timezone.utc)
    if not end_text:
        span = timedelta(seconds=1) if start_has_time else timedelta(days=1)
        return start_utc, start_utc + span
    end = _parse_delete_time(end_text)
    if end is None:
        return None
    end_at, end_has_time = end
    end_utc = end_at.replace(tzinfo=end_at.tzinfo or local_tz).astimezone(timezone.utc)
    if not end_has_time:
        end_utc += timedelta(days=1)
    return start_utc, end_utc


def _as_utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _match_delete_rows(
    session: SessionDep, rows: list[tuple[int, str, str, str]]
) -> tuple[list[dict], list[dict], list[QualificationInfo]]:
    matched: list[dict] = []
    unmatched: list[dict] = []
    targets: list[QualificationInfo] = []
    for row_idx, signature, start_text, end_text in rows:
        entry = {"row": row_idx, "signature": signature, "start": start_text or None, "end": end_text or None}
        if not signature:
            unmatched.append({**entry, "reason": "签名为空"})
            continue
        window = _resolve_delete_window(start_text, end_text)
        if window is None:
            unmatched.append({**entry, "reason": "时间格式无效"})
            continue
        start_utc, end_utc = window
        existing = session.exec(
            select(QualificationInfo).where(
                QualificationInfo.sms_signature == signature,
                QualificationInfo.archived == False,  # noqa: E712
            )
        ).all()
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
    return matched, unmatched, targets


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
    ], 2):
        notes.cell(row=i, column=1, value=note)

    output = io.BytesIO()
    wb.save(output)
    return StreamingResponse(
        io.BytesIO(output.getvalue()),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote('资质批量删除模板.xlsx')}"},
    )


@router.post("/import/parse-delete", dependencies=[write_perm])
def parse_qualification_delete_list(*, session: SessionDep, file: UploadFile = File(...)) -> Any:
    rows = _parse_qualification_delete_rows(file.file.read(), file.filename or "")
    matched, unmatched, _targets = _match_delete_rows(session, rows)
    return {
        "total": len(rows),
        "matched_count": sum(len(m["records"]) for m in matched),
        "matched": matched,
        "unmatched": unmatched,
    }


@router.post("/import/delete", dependencies=[write_perm])
def delete_qualifications_by_import(
    *, session: SessionDep, file: UploadFile = File(...), current_user: CurrentUser, request: Request
) -> Any:
    rows = _parse_qualification_delete_rows(file.file.read(), file.filename or "")
    matched, unmatched, targets = _match_delete_rows(session, rows)
    for db_obj in targets:
        delete_qualification(session=session, db_obj=db_obj)
    deleted_count = len(targets)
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
```

说明：`_match_delete_rows` 的 `session` 参数直接标注为 `SessionDep`（该文件未单独导入 `Session`）。

- [ ] **Step 5: 运行测试确认通过**

Run: `cd backend && uv run pytest app/tests/api/routes/test_qualifications.py -q`
Expected: 全部 PASS

- [ ] **Step 6: 质量检查**

Run: `cd backend && uv run ruff check app/api/routes/qualifications.py && uv run mypy app/api/routes/qualifications.py`
Expected: 无错误

- [ ] **Step 7: Commit**

```bash
git add backend/app/api/routes/qualifications.py backend/app/tests/api/routes/test_qualifications.py
git commit -m "feat(qualification): 支持表格导入按签名加时间批量删除"
```

---

### Task 7: 导入删除弹窗与入口（需求 3 前端）

**Files:**
- Modify: `frontend/src/lib/api/qualifications.ts:108`（在 `downloadQualificationTemplate` 之后插入）
- Create: `frontend/src/features/qualifications/components/import-delete-dialog.tsx`
- Modify: `frontend/src/features/qualifications/index.tsx:64,80,447,734`

**Interfaces:**
- Consumes: Task 6 的三个接口
- Produces: `ImportDeleteDialog({ open, onOpenChange, onSuccess })`

- [ ] **Step 1: 新增 API 调用**

在 `frontend/src/lib/api/qualifications.ts` 的 `downloadQualificationTemplate` 函数之后插入：

```ts
export interface ImportDeleteRecord {
  id: string
  enterprise_name: string
  library: string
  created_at: string
}

export interface ImportDeleteMatchedRow {
  row: number
  signature: string
  start: string | null
  end: string | null
  records: ImportDeleteRecord[]
}

export interface ImportDeleteUnmatchedRow {
  row: number
  signature: string
  start: string | null
  end: string | null
  reason: string
}

export interface ImportDeleteResult {
  total: number
  matched_count: number
  matched: ImportDeleteMatchedRow[]
  unmatched: ImportDeleteUnmatchedRow[]
  deleted_count?: number
}

export const parseQualificationDeleteList = async (
  file: File
): Promise<ImportDeleteResult> => {
  const form = new FormData()
  form.append('file', file)
  const response = await api.post(
    '/api/v1/qualifications/import/parse-delete',
    form
  )
  return response.data
}

export const deleteQualificationsByImport = async (
  file: File
): Promise<ImportDeleteResult> => {
  const form = new FormData()
  form.append('file', file)
  const response = await api.post('/api/v1/qualifications/import/delete', form)
  return response.data
}

export const downloadQualificationDeleteTemplate = async (): Promise<void> => {
  const response = await api.get('/api/v1/qualifications/delete-template', {
    responseType: 'blob',
  })
  const url = window.URL.createObjectURL(new Blob([response.data]))
  const link = document.createElement('a')
  link.href = url
  link.setAttribute('download', '资质批量删除模板.xlsx')
  document.body.appendChild(link)
  link.click()
  link.remove()
  window.URL.revokeObjectURL(url)
}
```

- [ ] **Step 2: 新建弹窗组件**

创建 `frontend/src/features/qualifications/components/import-delete-dialog.tsx`（无分号、单引号，与 `sub-port-library/components/import-delete-dialog.tsx` 风格一致）：

```tsx
import { useEffect, useRef, useState } from 'react'
import { toast } from 'sonner'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import {
  deleteQualificationsByImport,
  downloadQualificationDeleteTemplate,
  parseQualificationDeleteList,
} from '@/lib/api/qualifications'
import type { ImportDeleteResult } from '@/lib/api/qualifications'

interface Props {
  open: boolean
  onOpenChange: (open: boolean) => void
  onSuccess: () => void
}

function extractErrorDetail(err: unknown): string {
  const detail = (err as { response?: { data?: { detail?: unknown } } })?.response?.data
    ?.detail
  if (typeof detail === 'string') return detail
  return '操作失败，请检查文件格式'
}

export function ImportDeleteDialog({ open, onOpenChange, onSuccess }: Props) {
  const [file, setFile] = useState<File | null>(null)
  const [parsing, setParsing] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [preview, setPreview] = useState<ImportDeleteResult | null>(null)
  const [confirmOpen, setConfirmOpen] = useState(false)
  const fileInputRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    if (!open) {
      setFile(null)
      setPreview(null)
      setParsing(false)
      setDeleting(false)
      setConfirmOpen(false)
    }
  }, [open])

  const handleParse = async () => {
    if (!file) return
    setParsing(true)
    setPreview(null)
    try {
      setPreview(await parseQualificationDeleteList(file))
    } catch (err) {
      toast.error(extractErrorDetail(err))
    } finally {
      setParsing(false)
    }
  }

  const handleConfirmDelete = async () => {
    if (!file) return
    setDeleting(true)
    try {
      const result = await deleteQualificationsByImport(file)
      const unmatchedCount = result.unmatched.length
      toast.success(
        `删除完成：已删除 ${result.deleted_count ?? 0} 条${unmatchedCount > 0 ? `，未匹配 ${unmatchedCount} 条` : ''}`
      )
      setConfirmOpen(false)
      onSuccess()
      onOpenChange(false)
    } catch (err) {
      toast.error(extractErrorDetail(err))
    } finally {
      setDeleting(false)
    }
  }

  return (
    <>
      <Dialog open={open} onOpenChange={onOpenChange}>
        <DialogContent className='sm:max-w-[640px]'>
          <DialogHeader>
            <DialogTitle>导入删除清单</DialogTitle>
            <DialogDescription>
              上传包含「短信签名、开始时间、结束时间」的 Excel/CSV 文件，按签名 + 导入时间匹配后删除。
              <Button
                variant='link'
                size='sm'
                className='h-auto px-0 py-0 align-baseline'
                onClick={() => downloadQualificationDeleteTemplate()}
              >
                下载模板
              </Button>
            </DialogDescription>
          </DialogHeader>

          <div className='space-y-4'>
            <div className='rounded-lg border-2 border-dashed p-6 text-center'>
              <p className='text-sm text-muted-foreground'>
                选择 Excel 或 CSV 文件（.xlsx / .csv）
              </p>
              <div className='mt-3'>
                <Input
                  ref={fileInputRef}
                  type='file'
                  accept='.xlsx,.csv'
                  onChange={(e) => {
                    const f = e.target.files?.[0]
                    if (f) {
                      setFile(f)
                      setPreview(null)
                    }
                  }}
                  className='hidden'
                  id='qualification-import-delete-input'
                />
                <Button
                  variant='outline'
                  size='sm'
                  onClick={() => fileInputRef.current?.click()}
                >
                  选择文件
                </Button>
              </div>
              {file && <p className='mt-2 text-sm text-primary'>{file.name}</p>}
            </div>

            {preview && (
              <div className='space-y-2'>
                <p className='text-sm'>
                  共解析 <span className='font-medium'>{preview.total}</span> 行，匹配到{' '}
                  <span className='font-medium text-red-600'>{preview.matched_count}</span> 条将被删除
                  {preview.unmatched.length > 0 && (
                    <>
                      ，<span className='font-medium text-amber-600'>{preview.unmatched.length}</span> 行未匹配
                    </>
                  )}
                </p>

                {preview.matched_count > 0 && (
                  <div className='max-h-48 overflow-auto rounded border'>
                    <table className='w-full text-xs'>
                      <thead>
                        <tr className='bg-muted'>
                          <th className='p-1 text-left'>签名</th>
                          <th className='p-1 text-left'>企业名称</th>
                          <th className='p-1 text-left'>库</th>
                          <th className='p-1 text-left'>导入时间</th>
                        </tr>
                      </thead>
                      <tbody>
                        {preview.matched.flatMap((m) =>
                          m.records.map((r) => (
                            <tr key={r.id} className='border-t'>
                              <td className='p-1'>{m.signature}</td>
                              <td className='p-1'>{r.enterprise_name}</td>
                              <td className='p-1'>{r.library === 'primary' ? '主库' : '备用库'}</td>
                              <td className='p-1'>{r.created_at}</td>
                            </tr>
                          ))
                        )}
                      </tbody>
                    </table>
                  </div>
                )}

                {preview.unmatched.length > 0 && (
                  <div className='max-h-40 overflow-auto rounded border'>
                    <table className='w-full text-xs'>
                      <thead>
                        <tr className='bg-muted'>
                          <th className='p-1 text-left'>行号</th>
                          <th className='p-1 text-left'>签名</th>
                          <th className='p-1 text-left'>开始时间</th>
                          <th className='p-1 text-left'>结束时间</th>
                          <th className='p-1 text-left'>原因</th>
                        </tr>
                      </thead>
                      <tbody>
                        {preview.unmatched.map((u) => (
                          <tr key={u.row} className='border-t'>
                            <td className='p-1'>{u.row}</td>
                            <td className='p-1'>{u.signature || '-'}</td>
                            <td className='p-1'>{u.start || '-'}</td>
                            <td className='p-1'>{u.end || '-'}</td>
                            <td className='p-1 text-amber-600'>{u.reason}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            )}
          </div>

          <DialogFooter>
            <Button variant='outline' onClick={() => onOpenChange(false)} disabled={deleting}>
              取消
            </Button>
            {!preview ? (
              <Button onClick={handleParse} disabled={!file || parsing}>
                {parsing ? '解析中...' : '解析文件'}
              </Button>
            ) : (
              <Button
                variant='destructive'
                onClick={() => setConfirmOpen(true)}
                disabled={deleting || preview.matched_count === 0}
              >
                确认删除 {preview.matched_count} 条
              </Button>
            )}
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <AlertDialog open={confirmOpen} onOpenChange={setConfirmOpen}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>再次确认删除</AlertDialogTitle>
            <AlertDialogDescription>
              将删除 {preview?.matched_count ?? 0} 条资质，删除后将从列表和后续报备选择中隐藏，历史报备文件不受影响。确定继续？
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={deleting}>取消</AlertDialogCancel>
            <AlertDialogAction
              className='bg-red-600 hover:bg-red-700'
              disabled={deleting}
              onClick={handleConfirmDelete}
            >
              {deleting ? '删除中...' : '确认删除'}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  )
}
```

- [ ] **Step 3: 页面加入口**

在 `frontend/src/features/qualifications/index.tsx`：

(a) `import { ImportDialog } from '@/components/shared/import-dialog'` 之后加：

```tsx
import { ImportDeleteDialog } from './components/import-delete-dialog'
```

(b) `const [importDialogOpen, setImportDialogOpen] = useState(false)` 之后加：

```tsx
  const [importDeleteOpen, setImportDeleteOpen] = useState(false)
```

(c) 在「删除 (selectedCount)」按钮所在的 `{has('qualification:write') && selectedCount > 0 && (...)}` 块之后、刷新按钮之前插入：

```tsx
            {has('qualification:write') && (
              <Button variant='outline' onClick={() => setImportDeleteOpen(true)}>
                <Trash2 className='mr-2 h-4 w-4' />
                导入删除
              </Button>
            )}
```

(d) 在 `<ImportDialog ... />` 之后加：

```tsx
      <ImportDeleteDialog
        open={importDeleteOpen}
        onOpenChange={setImportDeleteOpen}
        onSuccess={() =>
          queryClient.invalidateQueries({ queryKey: ['qualifications'] })
        }
      />
```

- [ ] **Step 4: 验证**

Run: `cd frontend && pnpm run lint && pnpm run build`
Expected: lint 无错误，构建成功。若 eslint 报格式问题，按提示修正（不改逻辑）。

- [ ] **Step 5: 浏览器手动验证**

Run: `cd backend && fastapi dev app/main.py` 与 `cd frontend && pnpm run dev`，登录后进入「资质管理」：
1. 点「导入删除」→ 弹窗打开，点「下载模板」能下载《资质批量删除模板.xlsx》，首行为 短信签名 / 开始时间 / 结束时间。
2. 用模板填一行已存在签名 + 导入日期，选择文件 →「解析文件」→ 显示匹配 1 条及明细。
3. 再加一行不存在签名 → 解析 → 显示 1 行未匹配、原因「签名不存在」。
4. 点「确认删除 1 条」→ 弹出二次确认 → 确认 → toast「删除完成：已删除 1 条」，列表刷新后该记录消失。
5. 「操作日志」页能看到 `import_batch_delete` 记录。

- [ ] **Step 6: Commit**

```bash
git add frontend/src/lib/api/qualifications.ts frontend/src/features/qualifications/components/import-delete-dialog.tsx frontend/src/features/qualifications/index.tsx
git commit -m "feat(qualification): 新增导入删除弹窗"
```

---

## 收尾验证

- [ ] Run: `cd backend && uv run pytest && uv run ruff check . && uv run mypy .`
  Expected: 全部通过
- [ ] Run: `cd frontend && pnpm run lint && pnpm run build`
  Expected: 通过
- [ ] 浏览器回归「报备管理 → 创建任务」：选多资质生成，确认不再误报「创建失败」；故意制造后端 4xx 时提示显示后端 detail。
- [ ] 浏览器回归「签名导入」弹窗：选定某导入秒后，创建页已选资质顺序与导入 Excel 行顺序一致。
