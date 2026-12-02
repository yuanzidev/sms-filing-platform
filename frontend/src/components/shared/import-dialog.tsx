import { useState, useRef, useEffect, useMemo } from 'react'
import { Upload, Download } from 'lucide-react'
import { toast } from 'sonner'
import { cn } from '@/lib/utils'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'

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

interface ImportDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  title: string
  onDownloadTemplate: () => void
  onImport: (file: File, overwrite: boolean) => Promise<ImportResult>
  onPreview?: (file: File) => Promise<ImportPreviewResult>
  onSuccess: () => void
  onDownloadErrorReport?: (errors: ImportErrorItem[]) => Promise<void>
  onDownloadReconcileReport?: (rows: ImportRowResult[]) => Promise<void>
  allowOverwrite?: boolean
}

type ImportRequestError = {
  response?: {
    status?: number
    data?: {
      detail?: unknown
    }
  }
}

function asImportRequestError(err: unknown): ImportRequestError {
  if (typeof err === 'object' && err !== null && 'response' in err) {
    return err as ImportRequestError
  }
  return {}
}

function getMessageFromDetail(detail: unknown) {
  if (typeof detail === 'object' && detail !== null) {
    const record = detail as Record<string, unknown>
    const message = record.msg ?? record.message
    if (typeof message === 'string') return message
  }
  return null
}

function getImportErrorDetail(err: unknown, fallback: string) {
  const response = asImportRequestError(err).response
  if (response?.status === 413) {
    return '上传文件过大或被代理/网关限制，请压缩 Excel 内图片后重试，或联系管理员调整上传大小限制。'
  }

  const detail = response?.data?.detail
  if (!detail) {
    return fallback
  }
  if (Array.isArray(detail)) {
    return detail
      .map((d) => getMessageFromDetail(d) || JSON.stringify(d))
      .join('；')
  }
  const message = getMessageFromDetail(detail)
  if (message) {
    return message
  }
  return String(detail)
}

const ACTION_BADGE: Record<
  ImportRowResult['action'],
  { label: string; className: string }
> = {
  insert: { label: '预计新增', className: 'bg-emerald-50 text-emerald-700 border-emerald-200' },
  inserted: { label: '已新增', className: 'bg-emerald-50 text-emerald-700 border-emerald-200' },
  update: { label: '预计覆盖', className: 'bg-blue-50 text-blue-700 border-blue-200' },
  updated: { label: '已覆盖', className: 'bg-blue-50 text-blue-700 border-blue-200' },
  skip: { label: '重复跳过', className: 'bg-amber-50 text-amber-700 border-amber-200' },
  skipped: { label: '重复跳过', className: 'bg-amber-50 text-amber-700 border-amber-200' },
  error: { label: '校验失败', className: 'bg-red-50 text-red-700 border-red-200' },
}

export function ImportDialog({
  open,
  onOpenChange,
  title,
  onDownloadTemplate,
  onImport,
  onPreview,
  onSuccess,
  onDownloadErrorReport,
  onDownloadReconcileReport,
  allowOverwrite = false,
}: ImportDialogProps) {
  const [file, setFile] = useState<File | null>(null)
  const [overwrite, setOverwrite] = useState(false)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [importErrors, setImportErrors] = useState<ImportErrorItem[]>([])
  const [unrecognizedHeaders, setUnrecognizedHeaders] = useState<string[]>([])
  const [previewData, setPreviewData] = useState<ImportPreviewResult | null>(null)
  const [previewLoading, setPreviewLoading] = useState(false)
  const [previewError, setPreviewError] = useState<string | null>(null)
  const [importResult, setImportResult] = useState<ImportResult | null>(null)
  const [rowFilter, setRowFilter] = useState<'all' | 'insert' | 'update' | 'skip' | 'error'>('all')
  const fileInputRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    if (!open) {
      setFile(null)
      setOverwrite(false)
      setError(null)
      setImportErrors([])
      setUnrecognizedHeaders([])
      setPreviewData(null)
      setPreviewError(null)
      setImportResult(null)
      setRowFilter('all')
    }
  }, [open])

  const handlePreview = async () => {
    if (!file || !onPreview) return
    setPreviewLoading(true)
    setPreviewError(null)
    setPreviewData(null)
    setImportResult(null)
    setRowFilter('all')
    try {
      const result = await onPreview(file)
      setPreviewData(result)
      setUnrecognizedHeaders(result.unrecognized_headers ?? [])
    } catch (err) {
      setPreviewError(getImportErrorDetail(err, '预览失败，请检查文件格式'))
    } finally {
      setPreviewLoading(false)
    }
  }

  const handleImport = async () => {
    if (!file) return
    setLoading(true)
    setError(null)
    setImportErrors([])
    setUnrecognizedHeaders([])
    setImportResult(null)
    try {
      const result = await onImport(file, overwrite)
      setUnrecognizedHeaders(result.unrecognized_headers ?? [])
      const hasErrors = result.errors && result.errors.length > 0
      if (hasErrors) {
        setImportErrors(result.errors)
        toast.error(
          `导入完成：新增 ${result.success_count} 条，更新 ${result.updated_count ?? 0} 条，失败 ${result.error_count} 条，跳过 ${result.skipped_count ?? 0} 条`
        )
        if (result.row_results && result.row_results.length > 0) {
          setImportResult(result)
          setPreviewData(null)
          setRowFilter('all')
          if (result.success_count > 0 || (result.updated_count ?? 0) > 0) {
            onSuccess()
          }
        }
      } else {
        const skippedCount = result.skipped_count ?? 0
        toast.success(
          result.message ||
            (result.updated_count
              ? `导入成功，新增 ${result.success_count} 条，更新 ${result.updated_count} 条，重复跳过 ${skippedCount} 条`
              : skippedCount > 0
                ? `导入成功，新增 ${result.success_count} 条，重复跳过 ${skippedCount} 条`
                : '导入成功')
        )
        onSuccess()
        if (result.row_results && result.row_results.length > 0) {
          setImportResult(result)
          setPreviewData(null)
          setRowFilter('all')
        } else {
          onOpenChange(false)
          setFile(null)
        }
      }
    } catch (err) {
      setError(getImportErrorDetail(err, '导入失败，请检查文件格式和数据'))
    } finally {
      setLoading(false)
    }
  }

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0]
    if (f) {
      setFile(f)
      setError(null)
      setImportErrors([])
      setUnrecognizedHeaders([])
      setPreviewData(null)
      setPreviewError(null)
      setImportResult(null)
      setRowFilter('all')
    }
  }

  const previewColumns = previewData
    ? (previewData.headers ?? []).filter(
        (h) => h && !(previewData.unrecognized_headers ?? []).includes(h)
      )
    : []
  const previewRowValues = previewData
    ? (previewData.rows ?? []).map((row) => Object.values(row))
    : []

  const activeRowResults = useMemo(
    () => importResult?.row_results ?? previewData?.row_results ?? [],
    [importResult, previewData]
  )
  const filteredRowResults = useMemo(() => {
    if (rowFilter === 'all') return activeRowResults
    return activeRowResults.filter((item) => {
      if (rowFilter === 'insert') return item.action === 'insert' || item.action === 'inserted'
      if (rowFilter === 'update') return item.action === 'update' || item.action === 'updated'
      if (rowFilter === 'skip') return item.action === 'skip' || item.action === 'skipped'
      return item.action === 'error'
    })
  }, [activeRowResults, rowFilter])

  const isWideDialog = !!(previewData?.summary || importResult?.row_results?.length)

  const handleDownloadErrorReport = async () => {
    if (!onDownloadErrorReport || importErrors.length === 0) return
    try {
      await onDownloadErrorReport(importErrors)
    } catch {
      toast.error('错误报告下载失败')
    }
  }

  const handleDownloadReconcile = async () => {
    if (!onDownloadReconcileReport || activeRowResults.length === 0) return
    try {
      await onDownloadReconcileReport(activeRowResults)
    } catch {
      toast.error('核对明细表下载失败')
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className={cn('max-h-[90vh] overflow-y-auto', isWideDialog && 'sm:max-w-3xl')}>
        <DialogHeader>
          <DialogTitle>导入{title}</DialogTitle>
          <DialogDescription>
            还没有模板？{' '}
            <button
              type='button'
              className='text-primary hover:text-primary/80 underline underline-offset-2'
              onClick={onDownloadTemplate}
            >
              <Download className='mr-1 inline-block h-3 w-3' />
              下载模板
            </button>
          </DialogDescription>
        </DialogHeader>

        <div className='space-y-4'>
          <div className='rounded-lg border-2 border-dashed p-5 text-center'>
            <Upload className='text-muted-foreground mx-auto h-7 w-7' />
            <p className='text-muted-foreground mt-2 text-sm'>
              选择 Excel 文件（.xlsx 或 .xls），单文件不超过 500MB
            </p>
            <div className='mt-3'>
              <Input
                ref={fileInputRef}
                type='file'
                accept='.xlsx,.xls'
                onChange={handleFileChange}
                className='hidden'
                id='import-file-input'
              />
              <Button
                variant='outline'
                size='sm'
                onClick={() => fileInputRef.current?.click()}
              >
                选择文件
              </Button>
            </div>
            {file && <p className='text-primary mt-2 text-sm'>{file.name}</p>}
          </div>

          {allowOverwrite && (
            <label className='flex items-center gap-2 text-sm'>
              <Checkbox
                checked={overwrite}
                onCheckedChange={(checked) => setOverwrite(checked === true)}
              />
              覆盖已有子端口记录（主端口号和子端口号相同）
            </label>
          )}

          {error && (
            <div className='bg-destructive/10 text-destructive rounded-md p-3 text-sm'>
              {error}
            </div>
          )}

          {previewError && (
            <div className='bg-destructive/10 text-destructive rounded-md p-3 text-sm'>
              {previewError}
            </div>
          )}

          {unrecognizedHeaders.length > 0 && (
            <div className='rounded-md bg-amber-50 p-3 text-sm text-amber-700'>
              以下表头未被识别，导入时将被忽略：
              <span className='font-medium'> {unrecognizedHeaders.join('、')}</span>
            </div>
          )}

          {previewData?.summary && (
            <div className='space-y-3 rounded-lg border p-3'>
              <div className='flex flex-wrap items-center justify-between gap-2'>
                <h4 className='text-sm font-medium'>导入前核对预估</h4>
                <div className='flex items-center gap-2'>
                  {onDownloadReconcileReport && activeRowResults.length > 0 && (
                    <Button variant='outline' size='sm' onClick={handleDownloadReconcile}>
                      <Download className='mr-1 h-3.5 w-3.5' />
                      导出预检明细
                    </Button>
                  )}
                  <Button
                    variant='ghost'
                    size='sm'
                    onClick={() => {
                      setPreviewData(null)
                      setPreviewError(null)
                    }}
                  >
                    收起预览
                  </Button>
                </div>
              </div>
              <div className='grid grid-cols-3 gap-2 text-xs sm:grid-cols-6'>
                <div className='bg-muted/50 rounded p-2'>
                  <div className='text-muted-foreground'>源表有效行</div>
                  <div className='text-base font-semibold'>{previewData.summary.total_rows}</div>
                </div>
                <div className='rounded bg-emerald-50 p-2 text-emerald-700'>
                  <div>预计新增</div>
                  <div className='text-base font-semibold'>{previewData.summary.will_insert_count}</div>
                </div>
                <div className='rounded bg-blue-50 p-2 text-blue-700'>
                  <div>预计覆盖</div>
                  <div className='text-base font-semibold'>{previewData.summary.will_update_count}</div>
                </div>
                <div className='rounded bg-amber-50 p-2 text-amber-700'>
                  <div>重复跳过</div>
                  <div className='text-base font-semibold'>{previewData.summary.will_skip_count}</div>
                </div>
                <div className='rounded bg-red-50 p-2 text-red-700'>
                  <div>校验失败</div>
                  <div className='text-base font-semibold'>{previewData.summary.error_count}</div>
                </div>
                <div className='bg-muted/50 rounded p-2'>
                  <div className='text-muted-foreground'>涉及签名数</div>
                  <div className='text-base font-semibold'>{previewData.summary.unique_signature_count}</div>
                </div>
              </div>
            </div>
          )}

          {importResult && (
            <div className='space-y-3 rounded-lg border border-emerald-200 bg-emerald-50/40 p-3'>
              <div className='flex flex-wrap items-center justify-between gap-2'>
                <div>
                  <h4 className='text-sm font-semibold text-emerald-800'>
                    导入核对结果{importResult.batch_no ? `（批次 ${importResult.batch_no}）` : ''}
                  </h4>
                  {importResult.message && (
                    <p className='text-muted-foreground mt-0.5 text-xs'>{importResult.message}</p>
                  )}
                </div>
                {onDownloadReconcileReport && activeRowResults.length > 0 && (
                  <Button variant='outline' size='sm' onClick={handleDownloadReconcile}>
                    <Download className='mr-1 h-3.5 w-3.5' />
                    下载核对明细表
                  </Button>
                )}
              </div>
              <div className='grid grid-cols-4 gap-2 text-xs'>
                <div className='rounded bg-white/80 p-2'>
                  <div className='text-muted-foreground'>已新增</div>
                  <div className='text-base font-semibold text-emerald-700'>{importResult.success_count}</div>
                </div>
                <div className='rounded bg-white/80 p-2'>
                  <div className='text-muted-foreground'>已覆盖</div>
                  <div className='text-base font-semibold text-blue-700'>{importResult.updated_count ?? 0}</div>
                </div>
                <div className='rounded bg-white/80 p-2'>
                  <div className='text-muted-foreground'>重复跳过</div>
                  <div className='text-base font-semibold text-amber-700'>{importResult.skipped_count ?? 0}</div>
                </div>
                <div className='rounded bg-white/80 p-2'>
                  <div className='text-muted-foreground'>校验失败</div>
                  <div className='text-base font-semibold text-red-700'>{importResult.error_count}</div>
                </div>
              </div>
            </div>
          )}

          {activeRowResults.length > 0 && (
            <div className='space-y-2'>
              <div className='flex flex-wrap items-center justify-between gap-2'>
                <span className='text-sm font-medium'>
                  逐行核对明细（显示 {filteredRowResults.length} / {activeRowResults.length} 行）
                </span>
                <div className='flex flex-wrap gap-1'>
                  {(
                    [
                      ['all', '全部'],
                      ['insert', '新增'],
                      ['update', '覆盖'],
                      ['skip', '跳过'],
                      ['error', '失败'],
                    ] as const
                  ).map(([key, label]) => (
                    <Button
                      key={key}
                      type='button'
                      size='sm'
                      variant={rowFilter === key ? 'default' : 'outline'}
                      className='h-7 px-2.5 text-xs'
                      onClick={() => setRowFilter(key)}
                    >
                      {label}
                    </Button>
                  ))}
                </div>
              </div>
              <div className='max-h-60 overflow-auto rounded border'>
                <table className='w-full text-xs'>
                  <thead className='bg-muted sticky top-0'>
                    <tr>
                      <th className='p-1.5 text-left whitespace-nowrap'>源行号</th>
                      <th className='p-1.5 text-left whitespace-nowrap'>企业名称</th>
                      <th className='p-1.5 text-left whitespace-nowrap'>短信签名</th>
                      <th className='p-1.5 text-left whitespace-nowrap'>责任人</th>
                      <th className='p-1.5 text-left whitespace-nowrap'>处理结果</th>
                      <th className='p-1.5 text-left whitespace-nowrap'>说明</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filteredRowResults.map((item) => {
                      const badge = ACTION_BADGE[item.action]
                      return (
                        <tr key={item.row} className='border-t'>
                          <td className='p-1.5 whitespace-nowrap'>{item.row}</td>
                          <td className='max-w-[160px] truncate p-1.5' title={item.enterprise_name}>
                            {item.enterprise_name || '-'}
                          </td>
                          <td className='max-w-[120px] truncate p-1.5' title={item.sms_signature}>
                            {item.sms_signature || '-'}
                          </td>
                          <td className='p-1.5 whitespace-nowrap'>{item.responsible_name || '-'}</td>
                          <td className='p-1.5 whitespace-nowrap'>
                            <span className={cn('inline-block rounded border px-1.5 py-0.5 text-[11px]', badge.className)}>
                              {badge.label}
                            </span>
                          </td>
                          <td className='p-1.5 text-muted-foreground'>{item.reason}</td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {previewData && !previewData.summary && (
            <div className='space-y-2'>
              <div className='flex items-center justify-between'>
                <h4 className='text-sm font-medium'>
                  数据预览（共 {previewData.total_data_rows} 行，显示前{' '}
                  {previewRowValues.length} 行）
                </h4>
                <Button
                  variant='outline'
                  size='sm'
                  onClick={() => {
                    setPreviewData(null)
                    setPreviewError(null)
                  }}
                >
                  收起预览
                </Button>
              </div>
              <div className='max-h-48 overflow-auto rounded border'>
                <table className='w-full text-xs'>
                  <thead>
                    <tr className='bg-muted'>
                      {previewColumns.map((h, i) => (
                        <th key={i} className='p-1 text-left whitespace-nowrap'>
                          {h}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {previewRowValues.map((values, rowIdx) => (
                      <tr key={rowIdx} className='border-t'>
                        {previewColumns.map((_, colIdx) => (
                          <td
                            key={colIdx}
                            className='max-w-[140px] truncate p-1'
                            title={values[colIdx] ?? ''}
                          >
                            {values[colIdx] || ''}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {importErrors.length > 0 && (
            <div className='mt-4 space-y-2'>
              <div className='flex items-center justify-between'>
                <h4 className='text-sm font-medium'>导入错误详情</h4>
                {onDownloadErrorReport && (
                  <Button
                    variant='outline'
                    size='sm'
                    onClick={handleDownloadErrorReport}
                  >
                    下载错误报告
                  </Button>
                )}
              </div>
              <div className='max-h-48 overflow-auto rounded border'>
                <table className='w-full text-xs'>
                  <thead>
                    <tr className='bg-muted'>
                      <th className='p-1 text-left'>行号</th>
                      <th className='p-1 text-left'>字段</th>
                      <th className='p-1 text-left'>值</th>
                      <th className='p-1 text-left'>原因</th>
                      <th className='p-1 text-left'>建议</th>
                    </tr>
                  </thead>
                  <tbody>
                    {importErrors.map((err, i) => (
                      <tr key={i} className='border-t'>
                        <td className='p-1'>{err.row}</td>
                        <td className='p-1'>{err.field}</td>
                        <td className='max-w-[100px] truncate p-1'>
                          {err.value}
                        </td>
                        <td className='p-1 text-red-600'>{err.reason}</td>
                        <td className='p-1'>{err.suggestion}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>

        <DialogFooter>
          {importResult ? (
            <Button onClick={() => onOpenChange(false)}>完成关闭</Button>
          ) : (
            <>
              <Button
                variant='outline'
                onClick={() => onOpenChange(false)}
                disabled={loading}
              >
                取消
              </Button>
              {onPreview && (
                <Button
                  variant='outline'
                  onClick={handlePreview}
                  disabled={!file || loading}
                >
                  {previewLoading ? '预检中...' : '预览核对'}
                </Button>
              )}
              <Button onClick={handleImport} disabled={!file || loading}>
                {loading ? '导入中...' : '确认导入'}
              </Button>
            </>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
