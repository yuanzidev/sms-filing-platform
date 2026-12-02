# 报备平台优化 11.0 — 设计文档

日期：2026-12-02
来源：客户需求文档《报备平台建议11.0(1).docx》，共 7 条。
决策记录：
- 需求 1（资质级别按签名管理）：已由 2026-12-02 提交（`8c73c0d` / `c4fb3d6` / `4a030b6`）的全局按短信签名管理及弹窗批量导入覆盖，本次不重复开发。
- 需求 6 & 7（同签名多条缺失与导入核对）：判重键扩展为 `(单位证件号/企业名, 短信签名, 责任人证件号/姓名, 短信模板内容, 引流号码, 引流短链, 引流长链)`；同时提供导入前逐行核对预览与导入后逐行核对结果及核对明细表下载。

---

## 需求 2：联通 5G 报备新增 3 个 Chatbot 字段（资质库 + 子端口库）

### 新增字段定义
| 字段名 | 展示标签 | 导入表头兼容（忽略大小写和空格） | 资质库类型 | 子端口库存储 |
| --- | --- | --- | --- | --- |
| `has_chatbot_registration` | 是否包含Chatbot注册 | `是否包含chatbot注册` / `是否包含 Chatbot 注册` | `bool \| None`（是/否） | `field_values["has_chatbot_registration"]`（`"是"`/`"否"`/`""`） |
| `chatbot_description` | Chatbot描述信息 | `Chatbot描述信息` / `Chatbot 描述信息` | `str \| None`（Text） | `field_values["chatbot_description"]` |
| `chatbot_category` | Chatbot分类 | `Chatbot分类` / `Chatbot 分类` | `str \| None`（VARCHAR 200） | `field_values["chatbot_category"]` |

### 覆盖范围
- **资质库后端**：
  - `QualificationInfoBase` / `QualificationInfoUpdate` 新增 3 字段 + Alembic 迁移。
  - `routes/qualifications.py`：表头映射支持去空白、忽略大小写匹配；`_QUALIFICATION_HEADERS` 与示例行补充 3 列；布尔校验加入 `has_chatbot_registration`；模板版本升级至 `资质导入模板_v4.xlsx`。
  - `services/export_field_registry.py`：注册 3 个 `source="qualification"` 字段，支持报备导出与字段组配置。
- **资质库前端**：
  - `types.ts` 补齐 3 字段；`qualification-dialog.tsx` 增加「5G/Chatbot 信息」编辑项；`qualification-detail-dialog.tsx` 详情展示 3 字段；下载模板文件名更新为 `资质导入模板_v4.xlsx`。
- **子端口库后端**：
  - `routes/sub_port_library.py`：`SUPPLEMENTAL_FIELDS` 新增 3 字段；导入表头解析支持忽略大小写和空格匹配；`GET /sub-port-library` 与 `GET /sub-port-library/export` 新增 `has_chatbot_registration` 筛选参数（支持 `是` / `否` / `__empty__`）。
  - `crud/sub_port_record.py`：`list_sub_port_records` 新增 `has_chatbot_registration` 过滤逻辑。
- **子端口库前端**：
  - `features/sub-port-library/fields.ts`：`SUPPLEMENTAL_FIELDS` 同步新增 3 字段，列表/编辑/导出自动展示。
  - `features/sub-port-library/index.tsx`：筛选区新增「是否包含 Chatbot 注册」下拉筛选（全部 / 是 / 否 / 未填写），同步透传导出和重置。

---

## 需求 3：子端口列表「主端口号」与「命名」列排布紧凑化

### 根因
`DataTable` 未对列宽做收缩控制，且 `主端口号` 列内联渲染了较大尺寸的「命名」按钮，导致 `主端口号` 与 `命名` 两列间出现大段空白、命名列过宽。

### 方案
- `frontend/src/components/shared/data-table/data-table.tsx`：读取列 `columnDef.meta` 的 `headerClassName` / `cellClassName` 并合并到 `TableHead` / `TableCell`，保持对全站其他表格 100% 向后兼容。
- `frontend/src/features/sub-port-library/index.tsx`：
  - `主端口号` 列设置 `w-[1%] whitespace-nowrap pr-2`，内联「命名」按钮改为紧凑样式（`h-6 px-1.5 text-xs text-muted-foreground`），与主端口号间距缩小至 `gap-1`。
  - `命名` 列（`resource_name_front`）设置 `w-[1%] whitespace-nowrap pl-1 pr-3 text-xs`，字体适当缩小、列宽自适应内容且不换行不截断。
  - `子端口号` / `状态` 列加 `whitespace-nowrap`，避免互相挤压换行。

---

## 需求 4：资质导入表补回「经办人手机号」

- `backend/app/api/routes/qualifications.py`：在 `_QUALIFICATION_HEADERS` 的「经办人证件号码」后补回 `"经办人手机号"`，同步在模板示例行补回 `"13900139000"`（导入映射 `_QUALIFICATION_HEADER_TO_FIELD["经办人手机号"] = "handler_phone"` 及报备导出回退逻辑已存在）。
- `frontend/src/features/qualifications/components/qualification-dialog.tsx`：在表单 Schema、初始值与「经办人信息」区块补回 `handler_phone` 输入框。

---

## 需求 5：备用库延迟划转（T+1）+ 划转留痕 + 划转明细查询

### 数据模型与迁移
1. `QualificationInfo` 新增留痕字段：
   - `source_batch_id: uuid.UUID | None`（索引，指向 `backup_import_batch.id`）
   - `promoted_from_library: str | None`（最大 20，划转前来源库，如 `"backup"`）
   - `promoted_at: datetime | None`（划入主库时间）
   - `promotion_note: str | None`（最大 200，如 `"已于 12月03日 自动划入主库"`）
2. 新增表 `backup_import_batch`（`BackupImportBatch`）：
   - `id`、`batch_no`（唯一，如 `BK20261202-173000-xxxx`）、`filename`、`imported_by_id`、`imported_by_name`
   - `imported_at`、`scheduled_promote_at`（次日 00:00 本地时间转 UTC）、`promoted_at`
   - `status`（`"pending"` / `"completed"`）
   - `total_count`、`new_count`、`updated_count`、`skipped_count`、`promoted_count`、`remained_count`
3. 新增表 `backup_promotion_log`（`BackupPromotionLog`）：
   - `id`、`batch_id`（可空，手工无批次记录划转也可留痕）、`qualification_id`
   - `enterprise_name`、`sms_signature`、`import_row_no`
   - `outcome`（`"promoted"` / `"remained"`）、`reason`（如 `"企业全称"` / `"规范简称"` / `"商标签名需人工核验"` / `"非企业全称或规范简称，需人工核验"` / `"主库已存在相同资质"` / `"人工确认划入"`）
   - `trigger_type`（`"auto_t1"` / `"manual_auto"` / `"manual"`）、`promoted_at`

### 核心业务行为
- **A. 导入即入备用库**：
  - `POST /qualifications/import`（`library="backup"`）：所有有效行统一写入 `library="backup"`，不做即时划转；创建一条 `BackupImportBatch` 并将该批次新增/更新的备用记录关联到 `source_batch_id`。
  - `create_qualification` / `update_qualification`：取消 `library="backup"` 时的即时自动划入主库行为，保持留在备用库。
- **B. 次日自动划转（T+1）**：
  - 新增 `backend/app/services/backup_promoter.py`：`run_due_backup_promotions(session, now=None)`。
  - 获取本地时区当日 00:00 对应的 UTC 时间 `today_start_utc`，使用 PostgreSQL 事务级咨询锁 `pg_try_advisory_xact_lock` 防止 4 个 uvicorn worker 并发重复执行。
  - 对所有 `library="backup" AND archived=False AND created_at < today_start_utc` 的记录逐条判定：
    - 命中 `auto_compliance_reason` 且主库无同 key → `library="primary"`、`promoted_from_library="backup"`、`promoted_at=now`、`promotion_note="已于 M月D日 自动划入主库"`，写 `BackupPromotionLog(outcome="promoted")`。
    - 命中合规但主库已有同 key → 留在备用库，写 `BackupPromotionLog(outcome="remained", reason="主库已存在相同资质")`。
    - 未命中合规 → 留在备用库，写 `BackupPromotionLog(outcome="remained", reason=不合规原因)`。
  - 同步刷新已到期且未完成的 `BackupImportBatch` 统计（`promoted_count`、`remained_count`、`status="completed"`、`promoted_at=now`）。
  - 在 `backend/app/main.py` 通过 FastAPI `lifespan` 启动轻量后台 `asyncio` 轮询任务（每 10 分钟检查一次，异常捕获打日志不中断进程）。
  - 保留并兼容手动「自动划入合规资质」和「人工确认划入」，划转时同样写入 `promoted_from_library`、`promoted_at`、`promotion_note`、`BackupPromotionLog` 并更新所属批次统计。
- **C. 备用库留痕展示**：
  - `GET /qualifications` 在 `library="backup"` 时新增筛选参数 `backup_status: Literal["all", "pending", "promoted"] = "all"`（以及可选 `source_batch_id`）：
    - `pending`：仅返回仍在备用库的记录（`library == "backup"`）。
    - `promoted`：返回已从备用库划入主库的留痕记录（`library == "primary" AND promoted_from_library == "backup"`）。
    - `all`（默认）：同时展示仍在备用库与已从备用库划入主库的留痕记录，保证同一批次名单完整可见。
  - 报备任务匹配（`get_qualifications_by_signatures`）与归档清理（`backup-cleanup`）严格只查 `library == "backup"`，不混入已划转记录。
  - 前端备用资质库表格增加「划转状态」列（展示 `已于 X月X日 自动划入主库` / `已于 X月X日 人工划入主库` / `待次日自动划转` / `待人工核验`）和「划转状态」筛选下拉；已划入主库的留痕行不可再次勾选划入主库。
- **D. 划转批次与明细查询**：
  - 新增接口：
    - `GET /qualifications/backup-batches`：分页查询备用库导入批次列表及划转统计。
    - `GET /qualifications/backup-batches/{batch_id}`：查询单批次汇总 + 逐条记录去向明细（行号、企业名称、短信签名、状态、原因、划转时间）。
    - `GET /qualifications/backup-batches/{batch_id}/export`：导出该批次划转明细 Excel。
  - 前端备用资质库页新增「划转批次明细」按钮与弹窗（`BackupBatchesDialog`），可查看各批次汇总、展开逐条划转结果并一键导出 Excel。

---

## 需求 6 & 7：判重口径修正 + 导入前预检核对 + 导入后逐行对齐

### 判重口径修正
- `backend/app/crud/qualification.py`：`qualification_signature_key`（及其别名 `_qualification_identity_key`）改为 7 元组：
  `(单位证件号码 or 企业名称, 短信签名, 责任人证件号码 or 责任人姓名, 短信模板内容, 引流号码, 引流短链, 引流长链)`（全部去首尾空白；短链回退 `link_address`）。
- 同一企业 + 同一签名下，不同责任人、不同模板/引流链接/引流号码均可独立入库，不再被误跳过；同时不含签名类型、业务字段、Chatbot、资质级别等字段，重导入补全这些字段仍整行覆盖。

### 导入前预检与导入后逐行核对
- 提取公共分析函数 `_analyze_qualification_import(session, content, library)`，供 `POST /qualifications/import/preview`（新增 `library` 表单参数，默认 `"primary"`）和 `POST /qualifications/import` 共同调用，确保预检数字与实际导入结果 100% 一致。
- `POST /qualifications/import/preview` 返回增强字段：
  - `summary`: `{ total_rows, will_insert_count, will_update_count, will_skip_count, error_count, unique_signature_count }`
  - `row_results`: `[{ row, enterprise_name, sms_signature, responsible_name, action: "insert"|"update"|"skip"|"error", reason }]`
- `POST /qualifications/import` 返回增强字段：
  - `batch_id`、`batch_no`（备用库导入时）
  - `row_results`: `[{ row, enterprise_name, sms_signature, responsible_name, action: "inserted"|"updated"|"skipped"|"error", reason, qualification_id }]`
- 新增 `POST /qualifications/import/reconcile-report`：接收 `row_results`，生成「导入核对明细表.xlsx」供用户逐行对齐源表。
- 前端 `ImportDialog`（向后兼容其他模块）：
  - 若 `previewData` 含 `summary` / `row_results`，展示预检汇总卡片与可按处理动作筛选的逐行核对表；
  - 若导入结果含 `row_results`，导入完成后保留弹窗展示最终核对结果、逐行对照表和「下载核对明细表」按钮，同时立刻触发 `onSuccess()` 刷新列表，用户核对完再手动关闭。
