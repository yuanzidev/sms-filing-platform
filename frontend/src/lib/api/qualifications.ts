import api from '../api'
import type {
  BatchSignatureResponse,
  QualificationInfo,
  QualificationListResponse,
  FileAttachmentPublic,
} from './types'

// 导入/预览/删除清单需上传完整 Excel（可能含大量图片，几十 MB），
// 且后端要做匹配计算，10 秒全局超时不够，单独放宽。
const IMPORT_TIMEOUT = 5 * 60 * 1000

export const getQualifications = async (params?: {
  page?: number
  page_size?: number
  enterprise_name?: string
  cert_number?: string
  identity_cert_number?: string
  sms_signature?: string
  sms_signature_mode?: 'contains' | 'exact'
  diversion_info?: string
  library?: 'primary' | 'backup'
  backup_status?: 'all' | 'pending' | 'promoted'
  source_batch_id?: string
  imported_by_id?: string
  signature_series?: string
  qualification_level?: 'P0' | 'P1' | 'P2'
  business_type?: string
  business_attribute?: string
}): Promise<QualificationListResponse> => {
  const response = await api.get('/api/v1/qualifications', { params })
  return response.data
}

export const getQualificationImporters = async (): Promise<{ id: string; name: string }[]> => {
  const response = await api.get('/api/v1/qualifications/importers')
  return response.data
}

export const getQualificationIdsByImporter = async (
  importedById: string, library: 'primary' | 'backup'
): Promise<string[]> => {
  const response = await api.get('/api/v1/qualifications/ids-by-importer', {
    params: { imported_by_id: importedById, library },
  })
  return response.data
}

export const getQualification = async (
  id: string
): Promise<QualificationInfo> => {
  const response = await api.get(`/api/v1/qualifications/${id}`)
  return response.data
}

export const getQualificationAttachments = async (
  id: string
): Promise<FileAttachmentPublic[]> => {
  const response = await api.get('/api/v1/files', {
    params: { entity_type: 'qualification_info', entity_id: id },
  })
  return response.data
}

export const uploadQualificationImage = async (
  entityId: string,
  file: File,
  fieldName: string
): Promise<FileAttachmentPublic> => {
  const formData = new FormData()
  formData.append('file', file)
  formData.append('entity_type', 'qualification_info')
  formData.append('entity_id', entityId)
  formData.append('field_name', fieldName)
  const response = await api.post('/api/v1/files/upload', formData)
  return response.data
}

export const createQualification = async (
  data: Partial<QualificationInfo>
): Promise<QualificationInfo> => {
  const response = await api.post('/api/v1/qualifications', data)
  return response.data
}

export const updateQualification = async (
  id: string,
  data: Partial<QualificationInfo>
): Promise<QualificationInfo> => {
  const response = await api.patch(`/api/v1/qualifications/${id}`, data)
  return response.data
}

export const deleteQualification = async (
  id: string
): Promise<{ message: string }> => {
  const response = await api.delete(`/api/v1/qualifications/${id}`)
  return response.data
}

export const batchDeleteQualifications = async (
  ids: string[]
): Promise<{ deleted_count: number }> => {
  const response = await api.post('/api/v1/qualifications/batch-delete', {
    ids,
  })
  return response.data
}

export const deleteQualificationsByImporter = async (
  importedById: string, library: 'primary' | 'backup'
): Promise<{ deleted_count: number }> => {
  const response = await api.post('/api/v1/qualifications/delete-by-importer', null, {
    params: { imported_by_id: importedById, library },
  })
  return response.data
}

export interface SignatureQualificationLevel {
  signature: string
  qualification_levels: ('P0' | 'P1' | 'P2')[]
  qualification_count: number
  mixed: boolean
}

export interface SignatureQualificationLevelsPage {
  data: SignatureQualificationLevel[]
  total: number
  page: number
  page_size: number
}

export const getSignatureQualificationLevels = async (params: {
  search: string
  page: number
  page_size: number
}): Promise<SignatureQualificationLevelsPage> => {
  const response = await api.get('/api/v1/qualifications/signature-levels', { params })
  return response.data
}

export const setSignatureQualificationLevels = async (
  signature: string,
  levels: ('P0' | 'P1' | 'P2')[]
): Promise<{ updated_count: number }> => {
  const response = await api.put('/api/v1/qualifications/signature-levels', { signature, levels })
  return response.data
}

export interface SignatureLevelsImportRow {
  row_number: number
  signature: string
  levels: string
}

export interface SignatureLevelsPreview {
  matched_count: number
  qualification_count: number
  errors: { row: number; reason: string }[]
}

export const previewSignatureLevelsImport = async (
  rows: SignatureLevelsImportRow[]
): Promise<SignatureLevelsPreview> => {
  const response = await api.post('/api/v1/qualifications/signature-levels/batch/preview', { rows })
  return response.data
}

export const applySignatureLevelsImport = async (
  rows: SignatureLevelsImportRow[]
): Promise<{
  updated_count: number
  matched_count?: number
  skipped_count?: number
  errors?: { row: number; reason: string }[]
}> => {
  const response = await api.post('/api/v1/qualifications/signature-levels/batch', { rows })
  return response.data
}

export const downloadQualificationTemplate = async (): Promise<void> => {
  const response = await api.get('/api/v1/qualifications/template', {
    responseType: 'blob',
  })
  const url = window.URL.createObjectURL(new Blob([response.data]))
  const link = document.createElement('a')
  link.href = url
  link.setAttribute('download', '资质导入模板_v4.xlsx')
  document.body.appendChild(link)
  link.click()
  link.remove()
  window.URL.revokeObjectURL(url)
}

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
    form,
    { timeout: IMPORT_TIMEOUT }
  )
  return response.data
}

export const deleteQualificationsByImport = async (
  file: File
): Promise<ImportDeleteResult> => {
  const form = new FormData()
  form.append('file', file)
  const response = await api.post('/api/v1/qualifications/import/delete', form, {
    timeout: IMPORT_TIMEOUT,
  })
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

export interface ImportErrorItem {
  row: number
  field: string
  value: string
  reason: string
  suggestion: string
}

export interface ImportRowResult {
  row: number
  enterprise_name: string
  sms_signature: string
  responsible_name: string
  action: 'insert' | 'update' | 'skip' | 'inserted' | 'updated' | 'skipped' | 'error'
  reason: string
  qualification_id?: string | null
}

export interface ImportPreviewSummary {
  total_rows: number
  will_insert_count: number
  will_update_count: number
  will_skip_count: number
  error_count: number
  unique_signature_count: number
}

export interface ImportResult {
  total: number
  success_count: number
  updated_count?: number
  error_count: number
  errors: ImportErrorItem[]
  message?: string
  batch_id?: string
  batch_no?: string
  skipped_count?: number
  skipped_rows?: number[]
  warnings?: string[]
  unrecognized_headers?: string[]
  row_results?: ImportRowResult[]
}

export interface ImportPreviewResult {
  headers: string[]
  rows: Record<string, string | null>[]
  unrecognized_headers: string[]
  total_data_rows: number
  summary?: ImportPreviewSummary
  row_results?: ImportRowResult[]
}

export const importQualifications = async (
  file: File,
  library: 'primary' | 'backup' = 'primary'
): Promise<ImportResult> => {
  const formData = new FormData()
  formData.append('file', file)
  formData.append('library', library)
  const response = await api.post('/api/v1/qualifications/import', formData, {
    timeout: IMPORT_TIMEOUT,
  })
  return response.data
}

export const previewQualificationsImport = async (
  file: File,
  library: 'primary' | 'backup' = 'primary'
): Promise<ImportPreviewResult> => {
  const formData = new FormData()
  formData.append('file', file)
  formData.append('library', library)
  const response = await api.post(
    '/api/v1/qualifications/import/preview',
    formData,
    {
      timeout: IMPORT_TIMEOUT,
    }
  )
  return response.data
}

export const downloadQualificationImportReconcileReport = async (
  rows: ImportRowResult[]
): Promise<void> => {
  const response = await api.post(
    '/api/v1/qualifications/import/reconcile-report',
    { rows },
    {
      responseType: 'blob',
    }
  )
  const url = window.URL.createObjectURL(new Blob([response.data]))
  const link = document.createElement('a')
  link.href = url
  link.setAttribute('download', '导入核对明细表.xlsx')
  document.body.appendChild(link)
  link.click()
  link.remove()
  window.URL.revokeObjectURL(url)
}

export const downloadQualificationImportErrorReport = async (
  errors: ImportErrorItem[]
): Promise<void> => {
  const response = await api.post(
    '/api/v1/qualifications/import/error-report',
    { errors },
    {
      responseType: 'blob',
    }
  )
  const url = window.URL.createObjectURL(new Blob([response.data]))
  const link = document.createElement('a')
  link.href = url
  link.setAttribute('download', '导入错误报告.xlsx')
  document.body.appendChild(link)
  link.click()
  link.remove()
  window.URL.revokeObjectURL(url)
}

export const getQualificationsBySignatures = async (
  signatures: string[],
  timeFilter?: { import_start: string; import_end: string; import_precision: 'month' | 'day' | 'second' },
  library: 'primary' | 'backup' = 'primary',
  businessFilters?: { business_type?: string; business_attribute?: string }
): Promise<BatchSignatureResponse> => {
  const response = await api.post(
    '/api/v1/qualifications/batch-by-signatures',
    { signatures, ...timeFilter, library, ...businessFilters }
  )
  return response.data
}

export interface SignatureSeriesRule {
  id: string
  pattern: string
  series_name: string
}

export const getSignatureSeriesRules = async (): Promise<SignatureSeriesRule[]> =>
  (await api.get('/api/v1/qualifications/series-rules')).data

export const saveSignatureSeriesRule = async (data: { pattern: string; series_name: string }, id?: string): Promise<SignatureSeriesRule> =>
  (await (id
    ? api.patch(`/api/v1/qualifications/series-rules/${id}`, data)
    : api.post('/api/v1/qualifications/series-rules', data))).data

export const saveSignatureSeriesRulesBatch = async (data: { patterns: string[]; series_name: string }): Promise<SignatureSeriesRule[]> =>
  (await api.post('/api/v1/qualifications/series-rules/batch', data)).data

export const deleteSignatureSeriesRule = async (id: string): Promise<void> => {
  await api.delete(`/api/v1/qualifications/series-rules/${id}`)
}

export const classifySignatures = async (
  signatures: string[], library: 'primary' | 'backup', seriesName?: string
): Promise<{ updated_count: number; unmatched_signatures: string[] }> =>
  (await api.post('/api/v1/qualifications/series-rules/classify-signatures', { signatures, library, series_name: seriesName })).data

export const cleanupBackupQualifications = async (filters: { before?: string; reported?: boolean; dry_run?: boolean; ids?: string[] }): Promise<{ count: number; ids: string[]; dry_run: boolean }> =>
  (await api.post('/api/v1/qualifications/backup-cleanup', filters)).data

export const promoteEligibleBackupQualifications = async (body: { dry_run: boolean; ids?: string[] }): Promise<{ count: number; ids: string[]; dry_run: boolean }> =>
  (await api.post('/api/v1/qualifications/backup-promote', body)).data

export const promoteBackupQualificationsManually = async (ids: string[]): Promise<{ count: number; ids: string[] }> =>
  (await api.post('/api/v1/qualifications/backup-promote/manual', { ids })).data

export interface BackupImportBatch {
  id: string
  batch_no: string
  filename: string
  imported_by_name: string
  imported_at: string
  scheduled_promote_at: string
  promoted_at: string | null
  status: 'pending' | 'completed'
  total_count: number
  new_count: number
  updated_count: number
  skipped_count: number
  promoted_count: number
  remained_count: number
}

export interface BackupImportBatchesResponse {
  data: BackupImportBatch[]
  total: number
  page: number
  page_size: number
}

export interface BackupPromotionItem {
  qualification_id: string
  import_row_no: number | null
  enterprise_name: string
  sms_signature: string | null
  responsible_name: string | null
  library: string
  outcome: 'pending' | 'promoted' | 'remained'
  reason: string
  promoted_at: string | null
  promotion_note: string | null
}

export interface BackupImportBatchDetail {
  batch: BackupImportBatch
  items: BackupPromotionItem[]
}

export const getBackupImportBatches = async (params?: {
  page?: number
  page_size?: number
}): Promise<BackupImportBatchesResponse> =>
  (await api.get('/api/v1/qualifications/backup-batches', { params })).data

export const getBackupImportBatchDetail = async (
  batchId: string
): Promise<BackupImportBatchDetail> =>
  (await api.get(`/api/v1/qualifications/backup-batches/${batchId}`)).data

export const exportBackupImportBatchDetail = async (
  batchId: string,
  batchNo: string
): Promise<void> => {
  const response = await api.get(
    `/api/v1/qualifications/backup-batches/${batchId}/export`,
    { responseType: 'blob' }
  )
  const url = window.URL.createObjectURL(new Blob([response.data]))
  const link = document.createElement('a')
  link.href = url
  link.setAttribute('download', `备用库划转明细_${batchNo}.xlsx`)
  document.body.appendChild(link)
  link.click()
  link.remove()
  window.URL.revokeObjectURL(url)
}
