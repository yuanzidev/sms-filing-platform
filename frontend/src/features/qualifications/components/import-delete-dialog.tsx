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
  const error = err as {
    code?: string
    response?: { data?: { detail?: unknown } }
  }
  // 超时/网络中断时后端没有返回 detail，不能误报成“文件格式”问题。
  if (error?.code === 'ECONNABORTED' || error?.code === 'ERR_NETWORK') {
    return '处理超时，请稍后重试；若清单较大请分批上传'
  }
  const detail = error?.response?.data?.detail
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
                            <tr key={`${m.row}:${r.id}`} className='border-t'>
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
