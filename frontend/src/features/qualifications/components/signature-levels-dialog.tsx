import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import {
  getSignatureQualificationLevels,
  setSignatureQualificationLevels,
  type SignatureQualificationLevel,
} from '@/lib/api/qualifications'
import { SignatureLevelsImport } from './signature-levels-import'

type Level = 'P0' | 'P1' | 'P2'

export function SignatureLevelsDialog({ open, onOpenChange }: {
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  const queryClient = useQueryClient()
  const [searchInput, setSearchInput] = useState('')
  const [search, setSearch] = useState('')
  const [page, setPage] = useState(1)
  const [importMode, setImportMode] = useState(false)
  const [selected, setSelected] = useState<SignatureQualificationLevel | null>(null)
  const [levels, setLevels] = useState<Level[]>([])
  const { data, isLoading } = useQuery({
    queryKey: ['signature-qualification-levels', search, page],
    queryFn: () => getSignatureQualificationLevels({ search, page, page_size: 20 }),
    enabled: open && !importMode,
  })
  const groups = data?.data ?? []
  const totalPages = Math.max(1, Math.ceil((data?.total ?? 0) / 20))
  const save = useMutation({
    mutationFn: () => setSignatureQualificationLevels(selected!.identity, selected!.signature, levels),
    onSuccess: (result) => {
      toast.success(`已更新 ${result.updated_count} 条报备资质的级别`)
      queryClient.invalidateQueries({ queryKey: ['signature-qualification-levels'] })
      queryClient.invalidateQueries({ queryKey: ['qualifications'] })
      setSelected(null)
    },
    onError: () => toast.error('更新签名资质级别失败'),
  })

  return (
    <Dialog open={open} onOpenChange={(next) => { onOpenChange(next); if (!next) { setSelected(null); setImportMode(false) } }}>
      <DialogContent className='max-h-[85vh] overflow-y-auto sm:max-w-3xl'>
        <DialogHeader><DialogTitle>管理签名资质级别</DialogTitle></DialogHeader>
        <p className='text-muted-foreground text-sm'>按单位证件号码和签名统一设置级别；没有证件号码时按企业名称匹配。同组所有报备资质会同步更新，其他信息不变。</p>
        {importMode ? (
          <SignatureLevelsImport
            onBack={() => setImportMode(false)}
            onDone={() => {
              queryClient.invalidateQueries({ queryKey: ['signature-qualification-levels'] })
              queryClient.invalidateQueries({ queryKey: ['qualifications'] })
              setImportMode(false)
            }}
          />
        ) : selected ? (
          <div className='space-y-4 rounded-md border p-4'>
            <div className='text-sm font-medium'>{selected.enterprise_name} · {selected.signature}</div>
            <p className='text-muted-foreground text-xs'>将更新 {selected.qualification_count} 条报备资质；不勾选可清除级别。</p>
            <div className='flex gap-6'>
              {(['P0', 'P1', 'P2'] as const).map((level) => (
                <label key={level} className='flex items-center gap-2'>
                  <Checkbox checked={levels.includes(level)} onCheckedChange={(checked) => setLevels((current) => checked ? [...current, level] : current.filter((item) => item !== level))} />
                  {level}
                </label>
              ))}
            </div>
            <div className='flex justify-end gap-2'>
              <Button variant='outline' onClick={() => setSelected(null)}>取消</Button>
              <Button disabled={save.isPending} onClick={() => save.mutate()}>保存</Button>
            </div>
          </div>
        ) : (
          <div className='space-y-3'>
            <div className='flex gap-2'>
              <form className='flex flex-1 gap-2' onSubmit={(event) => { event.preventDefault(); setPage(1); setSearch(searchInput.trim()) }}>
                <Input aria-label='搜索企业或签名' placeholder='搜索企业名称、证件号码或签名' value={searchInput} onChange={(event) => setSearchInput(event.target.value)} />
                <Button type='submit' variant='outline'>搜索</Button>
              </form>
              <Button onClick={() => setImportMode(true)}>批量导入</Button>
            </div>
            <div className='max-h-[45vh] space-y-1 overflow-y-auto'>
            {isLoading && <p className='text-muted-foreground py-4 text-center text-sm'>加载中…</p>}
            {!isLoading && groups.length === 0 && <p className='text-muted-foreground py-4 text-center text-sm'>没有匹配的签名</p>}
            {groups.map((item) => (
              <div key={`${item.identity}:${item.signature}`} className='flex items-center justify-between gap-3 rounded-md border px-3 py-2 text-sm'>
                <div className='min-w-0'>
                  <div className='truncate font-medium'>{item.enterprise_name} · {item.signature}</div>
                  <div className='text-muted-foreground text-xs'>{item.identity} · {item.qualification_count} 条资质</div>
                </div>
                <div className='flex shrink-0 items-center gap-3'>
                  <span>{item.mixed ? '级别不一致' : item.qualification_levels.join('、') || '-'}</span>
                  <Button size='sm' variant='outline' onClick={() => { setSelected(item); setLevels(item.qualification_levels) }}>设置级别</Button>
                </div>
              </div>
            ))}
            </div>
            <div className='flex items-center justify-between text-sm'>
              <span className='text-muted-foreground'>共 {data?.total ?? 0} 个签名 · 第 {page}/{totalPages} 页</span>
              <div className='flex gap-2'>
                <Button size='sm' variant='outline' disabled={page <= 1} onClick={() => setPage((current) => current - 1)}>上一页</Button>
                <Button size='sm' variant='outline' disabled={page >= totalPages} onClick={() => setPage((current) => current + 1)}>下一页</Button>
              </div>
            </div>
          </div>
        )}
      </DialogContent>
    </Dialog>
  )
}
