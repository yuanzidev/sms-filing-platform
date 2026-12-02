import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Download, ArrowLeft } from 'lucide-react'
import { toast } from 'sonner'
import {
  exportBackupImportBatchDetail,
  getBackupImportBatchDetail,
  getBackupImportBatches,
} from '@/lib/api/qualifications'
import { formatCN } from '@/lib/time'
import { cn } from '@/lib/utils'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'

interface Props {
  open: boolean
  onOpenChange: (open: boolean) => void
}

const OUTCOME_STYLE: Record<'pending' | 'promoted' | 'remained', { label: string; className: string }> = {
  promoted: { label: '已划入主库', className: 'border-emerald-200 bg-emerald-50 text-emerald-700' },
  remained: { label: '留在备用库', className: 'border-amber-200 bg-amber-50 text-amber-700' },
  pending: { label: '待次日划转', className: 'border-slate-200 bg-slate-50 text-slate-700' },
}

export function BackupBatchesDialog({ open, onOpenChange }: Props) {
  const [page, setPage] = useState(1)
  const [selectedBatchId, setSelectedBatchId] = useState<string | null>(null)
  const [outcomeFilter, setOutcomeFilter] = useState<'all' | 'promoted' | 'remained' | 'pending'>('all')

  const batchesQuery = useQuery({
    queryKey: ['backup-import-batches', page],
    queryFn: () => getBackupImportBatches({ page, page_size: 10 }),
    enabled: open && !selectedBatchId,
  })

  const detailQuery = useQuery({
    queryKey: ['backup-import-batch-detail', selectedBatchId],
    queryFn: () => getBackupImportBatchDetail(selectedBatchId!),
    enabled: open && !!selectedBatchId,
  })

  const batches = batchesQuery.data?.data ?? []
  const total = batchesQuery.data?.total ?? 0
  const totalPages = Math.max(1, Math.ceil(total / 10))
  const detail = detailQuery.data

  const filteredItems = (detail?.items ?? []).filter(
    (item) => outcomeFilter === 'all' || item.outcome === outcomeFilter
  )

  const handleExport = async () => {
    if (!detail) return
    try {
      await exportBackupImportBatchDetail(detail.batch.id, detail.batch.batch_no)
      toast.success('划转明细导出成功')
    } catch {
      toast.error('划转明细导出失败')
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next) {
          setSelectedBatchId(null)
          setOutcomeFilter('all')
        }
        onOpenChange(next)
      }}
    >
      <DialogContent className='max-h-[88vh] overflow-y-auto sm:max-w-4xl'>
        <DialogHeader>
          <DialogTitle>
            {selectedBatchId ? '备用库导入批次划转明细' : '备用库导入批次与 T+1 划转记录'}
          </DialogTitle>
          <DialogDescription>
            导入备用库的数据先整批留存，次日自动将符合规范的资质划入主库，并在此记录划转结果与原因。
          </DialogDescription>
        </DialogHeader>

        {selectedBatchId ? (
          <div className='space-y-4'>
            <div className='flex flex-wrap items-center justify-between gap-2'>
              <Button
                variant='outline'
                size='sm'
                onClick={() => {
                  setSelectedBatchId(null)
                  setOutcomeFilter('all')
                }}
              >
                <ArrowLeft className='mr-1 h-4 w-4' />
                返回批次列表
              </Button>
              {detail && (
                <Button variant='outline' size='sm' onClick={handleExport}>
                  <Download className='mr-1 h-4 w-4' />
                  导出划转明细
                </Button>
              )}
            </div>

            {detailQuery.isLoading || !detail ? (
              <div className='text-muted-foreground py-8 text-center text-sm'>加载批次明细中...</div>
            ) : (
              <>
                <div className='grid grid-cols-2 gap-2 rounded-lg border p-3 text-xs sm:grid-cols-5'>
                  <div>
                    <div className='text-muted-foreground'>批次号</div>
                    <div className='font-medium'>{detail.batch.batch_no}</div>
                  </div>
                  <div>
                    <div className='text-muted-foreground'>共导入</div>
                    <div className='text-base font-semibold'>{detail.batch.new_count + detail.batch.updated_count}</div>
                  </div>
                  <div>
                    <div className='text-muted-foreground'>已划入主库</div>
                    <div className='text-base font-semibold text-emerald-700'>{detail.batch.promoted_count}</div>
                  </div>
                  <div>
                    <div className='text-muted-foreground'>留在备用库</div>
                    <div className='text-base font-semibold text-amber-700'>{detail.batch.remained_count}</div>
                  </div>
                  <div>
                    <div className='text-muted-foreground'>计划划转时间</div>
                    <div className='font-medium'>{formatCN(detail.batch.scheduled_promote_at)}</div>
                  </div>
                </div>

                <div className='flex flex-wrap gap-1'>
                  {(
                    [
                      ['all', `全部 (${detail.items.length})`],
                      ['promoted', `已划入主库 (${detail.items.filter((i) => i.outcome === 'promoted').length})`],
                      ['remained', `留在备用库 (${detail.items.filter((i) => i.outcome === 'remained').length})`],
                      ['pending', `待次日划转 (${detail.items.filter((i) => i.outcome === 'pending').length})`],
                    ] as const
                  ).map(([key, label]) => (
                    <Button
                      key={key}
                      size='sm'
                      variant={outcomeFilter === key ? 'default' : 'outline'}
                      className='h-7 px-2.5 text-xs'
                      onClick={() => setOutcomeFilter(key)}
                    >
                      {label}
                    </Button>
                  ))}
                </div>

                <div className='max-h-[45vh] overflow-auto rounded border'>
                  <table className='w-full text-xs'>
                    <thead className='bg-muted sticky top-0'>
                      <tr>
                        <th className='p-2 text-left whitespace-nowrap'>源行号</th>
                        <th className='p-2 text-left whitespace-nowrap'>企业名称</th>
                        <th className='p-2 text-left whitespace-nowrap'>短信签名</th>
                        <th className='p-2 text-left whitespace-nowrap'>责任人</th>
                        <th className='p-2 text-left whitespace-nowrap'>当前去向</th>
                        <th className='p-2 text-left whitespace-nowrap'>原因 / 留痕说明</th>
                        <th className='p-2 text-left whitespace-nowrap'>划转时间</th>
                      </tr>
                    </thead>
                    <tbody>
                      {filteredItems.map((item) => {
                        const badge = OUTCOME_STYLE[item.outcome]
                        return (
                          <tr key={item.qualification_id} className='border-t'>
                            <td className='p-2 whitespace-nowrap'>{item.import_row_no ?? '-'}</td>
                            <td className='max-w-[180px] truncate p-2' title={item.enterprise_name}>
                              {item.enterprise_name}
                            </td>
                            <td className='max-w-[140px] truncate p-2' title={item.sms_signature || ''}>
                              {item.sms_signature || '-'}
                            </td>
                            <td className='p-2 whitespace-nowrap'>{item.responsible_name || '-'}</td>
                            <td className='p-2 whitespace-nowrap'>
                              <span className={cn('inline-block rounded border px-1.5 py-0.5 text-[11px]', badge.className)}>
                                {badge.label}
                              </span>
                            </td>
                            <td className='p-2 text-muted-foreground'>{item.promotion_note || item.reason}</td>
                            <td className='p-2 whitespace-nowrap'>
                              {item.promoted_at ? formatCN(item.promoted_at, { withSeconds: true }) : '-'}
                            </td>
                          </tr>
                        )
                      })}
                      {filteredItems.length === 0 && (
                        <tr>
                          <td colSpan={7} className='text-muted-foreground py-6 text-center'>
                            暂无记录
                          </td>
                        </tr>
                      )}
                    </tbody>
                  </table>
                </div>
              </>
            )}
          </div>
        ) : (
          <div className='space-y-3'>
            <div className='max-h-[55vh] overflow-auto rounded border'>
              <table className='w-full text-xs'>
                <thead className='bg-muted sticky top-0'>
                  <tr>
                    <th className='p-2 text-left whitespace-nowrap'>批次号</th>
                    <th className='p-2 text-left whitespace-nowrap'>文件名</th>
                    <th className='p-2 text-left whitespace-nowrap'>导入人</th>
                    <th className='p-2 text-left whitespace-nowrap'>导入时间</th>
                    <th className='p-2 text-left whitespace-nowrap'>导入/更新</th>
                    <th className='p-2 text-left whitespace-nowrap'>已划入主库</th>
                    <th className='p-2 text-left whitespace-nowrap'>留在备用库</th>
                    <th className='p-2 text-left whitespace-nowrap'>划转状态</th>
                    <th className='p-2 text-left whitespace-nowrap'>操作</th>
                  </tr>
                </thead>
                <tbody>
                  {batches.map((batch) => (
                    <tr key={batch.id} className='border-t'>
                      <td className='p-2 font-mono whitespace-nowrap'>{batch.batch_no}</td>
                      <td className='max-w-[150px] truncate p-2' title={batch.filename}>
                        {batch.filename || '-'}
                      </td>
                      <td className='p-2 whitespace-nowrap'>{batch.imported_by_name || '-'}</td>
                      <td className='p-2 whitespace-nowrap'>{formatCN(batch.imported_at, { withSeconds: true })}</td>
                      <td className='p-2 whitespace-nowrap'>
                        {batch.new_count} / {batch.updated_count}
                      </td>
                      <td className='p-2 font-medium text-emerald-700 whitespace-nowrap'>{batch.promoted_count}</td>
                      <td className='p-2 font-medium text-amber-700 whitespace-nowrap'>{batch.remained_count}</td>
                      <td className='p-2 whitespace-nowrap'>
                        <span
                          className={cn(
                            'inline-block rounded border px-1.5 py-0.5 text-[11px]',
                            batch.status === 'completed'
                              ? 'border-emerald-200 bg-emerald-50 text-emerald-700'
                              : 'border-slate-200 bg-slate-50 text-slate-700'
                          )}
                        >
                          {batch.status === 'completed' ? '已完成 T+1 划转' : '待次日自动划转'}
                        </span>
                      </td>
                      <td className='p-2 whitespace-nowrap'>
                        <Button
                          variant='link'
                          size='sm'
                          className='h-auto p-0 text-xs'
                          onClick={() => setSelectedBatchId(batch.id)}
                        >
                          查看明细
                        </Button>
                      </td>
                    </tr>
                  ))}
                  {!batchesQuery.isLoading && batches.length === 0 && (
                    <tr>
                      <td colSpan={9} className='text-muted-foreground py-8 text-center'>
                        暂无备用库导入批次记录
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
            {totalPages > 1 && (
              <div className='flex items-center justify-end gap-2 text-xs'>
                <Button
                  variant='outline'
                  size='sm'
                  disabled={page <= 1}
                  onClick={() => setPage((p) => p - 1)}
                >
                  上一页
                </Button>
                <span className='text-muted-foreground'>
                  第 {page} / {totalPages} 页（共 {total} 批）
                </span>
                <Button
                  variant='outline'
                  size='sm'
                  disabled={page >= totalPages}
                  onClick={() => setPage((p) => p + 1)}
                >
                  下一页
                </Button>
              </div>
            )}
          </div>
        )}
      </DialogContent>
    </Dialog>
  )
}
