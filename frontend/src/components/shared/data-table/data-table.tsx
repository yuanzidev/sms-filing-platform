import { useEffect, useState } from 'react'
import {
  type ColumnDef,
  type SortingState,
  type RowSelectionState,
  flexRender,
  getCoreRowModel,
  getSortedRowModel,
  useReactTable,
} from '@tanstack/react-table'
import { cn } from '@/lib/utils'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { Input } from '@/components/ui/input'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { EmptyState } from '@/components/shared/empty-state'

interface DataTableProps<TData, TValue> {
  columns: ColumnDef<TData, TValue>[]
  data: TData[]
  page: number
  pageSize: number
  total: number
  onPageChange: (page: number) => void
  onPageSizeChange?: (pageSize: number) => void
  onSortingChange?: (sorting: SortingState) => void
  enableRowSelection?: boolean
  rowSelection?: RowSelectionState
  onRowSelectionChange?: (selection: RowSelectionState) => void
  getRowId?: (originalRow: TData, index: number) => string
}

export function DataTable<TData, TValue>({
  columns,
  data,
  page,
  pageSize,
  total,
  onPageChange,
  onPageSizeChange,
  onSortingChange,
  enableRowSelection,
  rowSelection,
  onRowSelectionChange,
  getRowId,
}: DataTableProps<TData, TValue>) {
  const [sorting, setSorting] = useState<SortingState>([])
  const [internalRowSelection, setInternalRowSelection] =
    useState<RowSelectionState>({})
  const [pageInput, setPageInput] = useState(String(page))
  const effectiveRowSelection = rowSelection ?? internalRowSelection
  const shouldRenderSelectionColumn =
    !!enableRowSelection && !columns.some((column) => column.id === 'select')

  const table = useReactTable({
    data,
    columns,
    getRowId,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
    onSortingChange: (updater) => {
      const next = typeof updater === 'function' ? updater(sorting) : updater
      setSorting(next)
      onSortingChange?.(next)
    },
    onRowSelectionChange: (updater) => {
      const next =
        typeof updater === 'function' ? updater(effectiveRowSelection) : updater
      if (rowSelection === undefined) {
        setInternalRowSelection(next)
      }
      onRowSelectionChange?.(next)
    },
    enableRowSelection,
    state: { sorting, rowSelection: effectiveRowSelection },
  })

  const totalPages = Math.max(1, Math.ceil(total / pageSize))

  useEffect(() => {
    setPageInput(String(page))
  }, [page])

  const goToPage = () => {
    const nextPage = Number(pageInput)
    if (!Number.isFinite(nextPage)) {
      setPageInput(String(page))
      return
    }
    const normalizedPage = Math.min(
      Math.max(1, Math.trunc(nextPage)),
      totalPages
    )
    setPageInput(String(normalizedPage))
    if (normalizedPage !== page) {
      onPageChange(normalizedPage)
    }
  }

  const visibleColumnCount =
    columns.length + (shouldRenderSelectionColumn ? 1 : 0)

  return (
    <div className='space-y-4'>
      <div className='bg-card overflow-hidden rounded-lg border shadow-sm shadow-slate-950/5'>
        <Table>
          <TableHeader className='bg-muted/50'>
            {table.getHeaderGroups().map((headerGroup) => (
              <TableRow key={headerGroup.id}>
                {shouldRenderSelectionColumn && (
                  <TableHead className='h-11 w-10 px-3'>
                    <Checkbox
                      checked={
                        table.getIsAllPageRowsSelected()
                          ? true
                          : table.getIsSomePageRowsSelected()
                            ? 'indeterminate'
                            : false
                      }
                      onCheckedChange={(value) =>
                        table.toggleAllPageRowsSelected(!!value)
                      }
                      aria-label='选择全部'
                    />
                  </TableHead>
                )}
                {headerGroup.headers.map((header) => (
                  <TableHead
                    key={header.id}
                    className={cn('h-11 px-3', header.column.columnDef.meta?.className)}
                  >
                    {header.isPlaceholder
                      ? null
                      : flexRender(
                          header.column.columnDef.header,
                          header.getContext()
                        )}
                  </TableHead>
                ))}
              </TableRow>
            ))}
          </TableHeader>
          <TableBody>
            {table.getRowModel().rows?.length ? (
              table.getRowModel().rows.map((row) => (
                <TableRow
                  key={row.id}
                  data-state={row.getIsSelected() && 'selected'}
                  className='hover:bg-primary/5 data-[state=selected]:bg-primary/10'
                >
                  {shouldRenderSelectionColumn && (
                    <TableCell className='w-10 px-3 py-3'>
                      <Checkbox
                        checked={row.getIsSelected()}
                        onCheckedChange={(value) => row.toggleSelected(!!value)}
                        aria-label='选择行'
                      />
                    </TableCell>
                  )}
                  {row.getVisibleCells().map((cell) => (
                    <TableCell
                      key={cell.id}
                      className={cn('px-3 py-3', cell.column.columnDef.meta?.className)}
                    >
                      {flexRender(
                        cell.column.columnDef.cell,
                        cell.getContext()
                      )}
                    </TableCell>
                  ))}
                </TableRow>
              ))
            ) : (
              <TableRow>
                <TableCell
                  colSpan={visibleColumnCount}
                  className='h-32 text-center'
                >
                  <EmptyState
                    title='暂无数据'
                    description='尝试调整筛选条件，或新建一条记录。'
                    className='border-0 bg-transparent py-10'
                  />
                </TableCell>
              </TableRow>
            )}
          </TableBody>
        </Table>
      </div>
      <div className='flex flex-wrap items-center justify-between gap-3'>
        <div className='flex items-center gap-2'>
          <span className='text-muted-foreground text-sm'>共 {total} 条记录</span>
          {onPageSizeChange && (
            <Select value={String(pageSize)} onValueChange={(value) => onPageSizeChange(Number(value))}>
              <SelectTrigger className='h-8 w-28'><SelectValue /></SelectTrigger>
              <SelectContent>
                {[10, 20, 50, 100].map((size) => (
                  <SelectItem key={size} value={String(size)}>{size} 条/页</SelectItem>
                ))}
              </SelectContent>
            </Select>
          )}
        </div>
        <div className='flex flex-wrap items-center justify-end gap-2'>
          <Button
            variant='outline'
            size='sm'
            onClick={() => onPageChange(page - 1)}
            disabled={page <= 1}
          >
            上一页
          </Button>
          <span className='text-muted-foreground text-sm'>
            第 {page} / {totalPages} 页
          </span>
          <div className='flex items-center gap-2'>
            <span className='text-muted-foreground text-sm'>跳至</span>
            <Input
              type='number'
              min={1}
              max={totalPages}
              value={pageInput}
              onChange={(event) => setPageInput(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === 'Enter') {
                  goToPage()
                }
              }}
              onBlur={() => {
                if (!pageInput.trim()) {
                  setPageInput(String(page))
                }
              }}
              className='h-8 w-20'
            />
            <span className='text-muted-foreground text-sm'>页</span>
            <Button variant='outline' size='sm' onClick={goToPage}>
              跳转
            </Button>
          </div>
          <Button
            variant='outline'
            size='sm'
            onClick={() => onPageChange(page + 1)}
            disabled={page >= totalPages}
          >
            下一页
          </Button>
        </div>
      </div>
    </div>
  )
}
