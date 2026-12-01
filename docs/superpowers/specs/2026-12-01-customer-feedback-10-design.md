# 报备平台优化 10.0 — 设计文档

日期：2026-12-01
来源：客户需求文档《报备平台优化10.0.docx》，共 5 条。
决策记录：需求 1 加 `import_row_no` 列；需求 4 以「证件号码 + 签名」判定同一条并整行覆盖；需求 5 只写操作指引。

## 1. 导出顺序按导入顺序

### 根因
`backend/app/crud/qualification.py:153-188` `get_qualifications_by_signatures` 按 `created_at.desc()` 查出后，再按签名输入顺序重新分组，导致同一签名的记录全部相邻。导出页 `group_by_field` 默认"不分组"（`create.tsx:145`），`generate_excel` 的排序（`filing_tasks.py:210-211`）默认不触发，不改。

### 方案
- `QualificationInfo` 新增 `import_row_no: int | None`，记录该行在导入文件中的行号。
- `POST /qualifications/import`：Phase 1 新建对象时 `import_row_no = row_idx`；Phase 2 对本批所有对象统一 `created_at = updated_at = imported_at`（新记录与覆盖记录不跨秒，排序时才能按行号还原文件行序），匹配到已有记录时同步更新。
- `get_qualifications_by_signatures`：改为 `order_by(created_at.asc(), import_row_no.asc())`，删除按签名重分组逻辑；对月/日/秒精度及无时间条件统一生效。
- 历史数据 `import_row_no` 为空，Postgres ASC 默认 NULLS LAST，退化为按时间排序。
- Alembic 迁移：新增可空整数列。

## 2. 创建任务误报「创建失败」

### 根因
后端 `create_task` 同步生成（图片加载 → Excel → MinIO 上传），超过前端 axios 全局 10 秒超时（`frontend/src/lib/api.ts:55`）后前端报错，后端继续执行并落库。nginx `proxy_read_timeout 300s`。

### 方案
- `frontend/src/lib/api/filing-tasks.ts` `createFilingTask` 增加 `timeout: 5 * 60 * 1000`，与下载接口一致。
- `frontend/src/features/filing-management/create.tsx` `onError`：优先展示后端 `detail`，无则保留原提示。
- 不做异步化（超出本次范围）。

## 3. 表格导入批量删除资质

照搬子端口库「导入删除清单」模式（`sub-port-library/components/import-delete-dialog.tsx` + `parse-delete` / `delete` 接口）。

### 后端 `backend/app/api/routes/qualifications.py`
- `GET /qualifications/delete-template`（import_perm）：xlsx，列为 `短信签名 | 开始时间 | 结束时间`，示例行，填写说明 sheet。
- `POST /qualifications/import/parse-delete`（write_perm）：接收 `.xlsx` / `.csv`。每行解析为 `(签名, 开始时间, 结束时间)`。结束时间为空时：开始时间只填日期 → 整天 `[start, start+1天)`；填到时分秒 → 精确到秒 `[start, start+1s)`。填写结束时间则为时间段 `[start, end)`，结束时间只填日期时含该日整天。时间按本地时区转 UTC 后匹配 `created_at`，仅匹配 `archived == False`，不限主/备库。
  - 返回：`total`、`matched_count`、`matched: [{row, signature, start, end, records: [{id, enterprise_name, library, created_at}]}]`、`unmatched: [{row, signature, start, end, reason}]`，`reason` 为「签名为空」「时间格式无效」「签名不存在」或「时间不符」。签名为空或时间无法解析的行不参与匹配，直接列入未匹配。
  - CSV 按 UTF-8 读取（容忍 BOM）。
- `POST /qualifications/import/delete`（write_perm）：同样解析与匹配，按记录 id 去重后软删除（`archived = True`，与现有删除一致，保留外键引用），调用 `log_operation`（module=`qualifications`，action=`import_batch_delete`，detail 含 total / deleted / unmatched），返回 parse 结构加 `deleted_count`。`matched_count` 与 `deleted_count` 均按去重后的记录数计。
- 解析函数 `_parse_qualification_delete_list(content, filename)`：openpyxl 读 xlsx，标准库 `csv` 读 csv；时间支持 `YYYY-MM-DD`、`YYYY-MM-DD HH:MM`、`YYYY-MM-DD HH:MM:SS`、`/` 分隔及 Excel 日期单元格。

### 前端
- `frontend/src/lib/api/qualifications.ts`：新增 `parseQualificationDeleteList`、`deleteQualificationsByImport`、`downloadQualificationDeleteTemplate`。
- 新建 `frontend/src/features/qualifications/components/import-delete-dialog.tsx`：选择文件 → 下载模板 → 解析预览（匹配条数 + 匹配明细表；未匹配清单含原因）→「确认删除 N 条」→ AlertDialog 二次确认 → 执行 → toast 汇总 → 刷新列表。
- `frontend/src/features/qualifications/index.tsx`：现有「批量删除」旁增加「导入删除」入口，write 权限控制。

## 4. 重导入按「证件号码 + 签名」整行替换

### 根因
去重键为 22 个字段且包含 `signature_type`（`qualifications.py:284-307`）。新文件补充签名类型后键不同，被当作新记录插入，旧记录原样保留；即便匹配上也只回写 `qualification_levels`。

### 方案
- 新增 `_qualification_identity_key(obj)`：`(cert_number or enterprise_name, sms_signature)`，值去空白，证件号码为空时退回企业名称。替换 `_qualification_dedup_key` 在 `_load_existing_qualifications` 与 Phase 2 中的使用，删除 `_QUALIFICATION_DEDUP_FIELDS`。
- Phase 2 匹配到已有记录：用新对象覆盖 `QualificationInfoBase` 中除 `library` 外的全部字段；`qualification_levels` 为空时保留原值（维持模板说明第 9 条承诺）；`created_at = updated_at = imported_at`；同步 `import_row_no`。
- 文件内同键重复行仍按「重复跳过」处理（`skipped_rows`）。
- 库的判定与备选库自动升主库逻辑不变（键仍在各自库的字典内查找）。
- 匹配更新的行不重新提取图片（沿用现状，保留原图片）。
- 模板「填写说明」补充：「同一证件号码 + 签名视为同一条资质，重复导入将整行覆盖」。

## 5. 资质级别操作指引

- 新建 `docs/资质级别操作指引.md`：模板「资质级别」列填法（P0 / P1 / P2，顿号或逗号分隔，留空保留原级别）、列表页勾选后「批量设置级别」、重导入覆盖规则。
- 模板文件名 `资质导入模板_v2.xlsx` → `v3`，促使客户重新下载。

## 测试

后端 `uv run pytest`：
- 导入：写入 `import_row_no`；重导入补充 `signature_type` 不产生新记录且时间、类型更新；同证件 + 签名其他字段不同 → 覆盖；`qualification_levels` 留空保留原值。
- `get_qualifications_by_signatures`：按 `(created_at, import_row_no)` 排序，不再按签名分组。
- parse-delete：精确时间点、时间段、签名不存在、时间不符；delete：软删除 + 操作日志；delete-template：返回 xlsx。

前端：`pnpm run lint`、`pnpm run build`；浏览器验证创建任务不再误报、导入删除弹窗完整流程。

## 实施顺序

2 → 5 → 1 → 4 → 3。需求 1 与 4 同改导入路由，合并处理。
