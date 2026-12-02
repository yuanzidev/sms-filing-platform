import { useState } from 'react'
import * as XLSX from 'xlsx'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import {
  applySignatureLevelsImport,
  previewSignatureLevelsImport,
  type SignatureLevelsImportRow,
  type SignatureLevelsPreview,
} from '@/lib/api/qualifications'

const HEADERS = ['企业名称', '单位证件号码', '短信签名', '资质级别']

function downloadTemplate() {
  const sheet = XLSX.utils.aoa_to_sheet([
    HEADERS,
    ['示例企业', '913000000000000000', '示例签名', 'P1、P2'],
  ])
  const workbook = XLSX.utils.book_new()
  XLSX.utils.book_append_sheet(workbook, sheet, '签名资质级别')
  XLSX.writeFile(workbook, '签名资质级别导入模板.xlsx')
}

export function SignatureLevelsImport({ onDone, onBack }: {
  onDone: () => void
  onBack: () => void
}) {
  const [rows, setRows] = useState<SignatureLevelsImportRow[]>([])
  const [preview, setPreview] = useState<SignatureLevelsPreview | null>(null)
  const [fileName, setFileName] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const readFile = async (file?: File) => {
    setRows([])
    setPreview(null)
    setError('')
    setFileName(file?.name ?? '')
    if (!file) return
    try {
      const workbook = XLSX.read(await file.arrayBuffer())
      const sheet = workbook.Sheets[workbook.SheetNames[0]]
      const table = XLSX.utils.sheet_to_json<unknown[]>(sheet, {
        header: 1, defval: '', raw: false, blankrows: true,
      })
      const headers = (table[0] ?? []).map((value) => String(value).trim())
      const columns = HEADERS.map((header) => headers.indexOf(header))
      if (columns[2] < 0 || columns[3] < 0 || (columns[0] < 0 && columns[1] < 0)) {
        throw new Error('表格需要「短信签名」「资质级别」，以及「企业名称」或「单位证件号码」列')
      }
      const parsed = table.slice(1).map((cells, index) => ({
        row_number: index + 2,
        enterprise_name: String(cells[columns[0]] ?? '').trim(),
        cert_number: String(cells[columns[1]] ?? '').trim(),
        signature: String(cells[columns[2]] ?? '').trim(),
        levels: String(cells[columns[3]] ?? '').trim(),
      })).filter((row) => row.enterprise_name || row.cert_number || row.signature || row.levels)
      if (!parsed.length) throw new Error('表格中没有数据行')
      setRows(parsed)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : '表格读取失败')
    }
  }

  const runPreview = async () => {
    setBusy(true)
    setError('')
    try {
      setPreview(await previewSignatureLevelsImport(rows))
    } catch {
      setError('预览失败，请检查表格后重试')
    } finally {
      setBusy(false)
    }
  }

  const apply = async () => {
    setBusy(true)
    setError('')
    try {
      const result = await applySignatureLevelsImport(rows)
      toast.success(`已更新 ${result.updated_count} 条报备资质的级别`)
      onDone()
    } catch {
      setPreview(null)
      setError('保存失败，数据可能已变化，请重新预览')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className='space-y-4'>
      <p className='text-muted-foreground text-sm'>按单位和短信签名匹配已有资质。级别可填 P0、P1、P2，多个用顿号分隔；只更新级别。预览有错误时整批不会保存。</p>
      <Button variant='outline' onClick={downloadTemplate}>下载 Excel 模板</Button>
      <Input type='file' accept='.xlsx,.xls' aria-label='选择签名资质级别表格' onChange={(event) => readFile(event.target.files?.[0])} />
      {fileName && <p className='text-muted-foreground text-xs'>{fileName} · {rows.length} 行数据</p>}
      {error && <p className='text-destructive text-sm'>{error}</p>}
      {preview && (
        <div className='space-y-2 rounded-md border p-3 text-sm'>
          <p>匹配 {preview.matched_count} 个签名，涉及 {preview.qualification_count} 条报备资质；错误 {preview.errors.length} 行。</p>
          {preview.errors.length > 0 && (
            <div className='text-destructive max-h-40 overflow-y-auto text-xs'>
              {preview.errors.map((item) => <div key={item.row}>第 {item.row} 行：{item.reason}</div>)}
            </div>
          )}
        </div>
      )}
      <div className='flex justify-end gap-2'>
        <Button variant='outline' onClick={onBack}>返回列表</Button>
        <Button variant='outline' disabled={!rows.length || busy} onClick={runPreview}>预览导入</Button>
        <Button disabled={!preview || preview.errors.length > 0 || busy} onClick={apply}>确认导入</Button>
      </div>
    </div>
  )
}
