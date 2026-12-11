import { Fragment, useState, useMemo } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useNavigate } from '@tanstack/react-router'
import { type ColumnDef, type RowSelectionState } from '@tanstack/react-table'
import {
  ArrowLeft,
  ArrowRight,
  ChevronDown,
  ChevronRight,
  Loader2,
  Upload,
  X,
} from 'lucide-react'
import { toast } from 'sonner'
import { getExportGroups } from '@/lib/api/export-groups'
import { deleteFilingFillOption, getFilingFillOptions, saveFilingFillOption } from '@/lib/api/filing-fill-options'
import { getSubPortAvailability } from '@/lib/api/filing-sub-port-availability'
import { getPortInfos } from '@/lib/api/port-info'
import { getQualifications, getQualificationImporters, getQualificationIdsByImporter } from '@/lib/api/qualifications'
import { createSubPortRule, getSubPortRules } from '@/lib/api/sub-port-rules'
import type {
  QualificationInfo,
  ExportGroup,
  PortInfo,
  SubPortGenerationRule,
} from '@/lib/api/types'
import { useCreateFilingTask } from '@/hooks/use-filing-tasks'
import { usePermissions } from '@/hooks/use-permissions'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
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
import { Label } from '@/components/ui/label'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { Skeleton } from '@/components/ui/skeleton'
import { Header } from '@/components/layout/header'
import { Main } from '@/components/layout/main'
import { ProfileDropdown } from '@/components/profile-dropdown'
import { Search } from '@/components/search'
import { DataTable } from '@/components/shared/data-table/data-table'
import { ThemeSwitch } from '@/components/theme-switch'
import { SignatureImportDialog } from './components/signature-import-dialog'

type Step = 1 | 2 | 3 | 4 | 5
type SubPortRuleMode = 'random' | 'sequential' | 'fixed_suffix'
type AllocationMode = SubPortRuleMode | 'qualification_only'
type FillField = 'usage_category' | 'specific_usage' | 'sms_template_content'

const FIELD_LABEL_MAP: Record<string, string> = {
  carrier: '运营商',
  operation_type: '操作类型',
  main_port_number: '主端口号',
  sub_port_number: '子端口号',
  port_range: '码号使用范围',
  province: '接入省',
  city: '接入地市',
  port_type: '端口类型',
  port_activation_date: '端口入网时间',
  allow_self_extension: '是否允许自行扩展',
  business_attribute: '业务属性',
  business_type: '业务类型',
  business_subtype: '业务细类',
  specific_usage: '具体用途',
  sms_signature: '短信签名',
  is_gateway_signature: '是否网关签名',
  carrier_room: '运营商接入机房及设备',
  enterprise_room: '企业接入机房及设备',
  has_authorization: '是否具有授权书',
  auth_start_date: '授权开始日期',
  auth_end_date: '授权结束日期',
  sms_template_content: '短信模板内容',
  submit_unit: '报送单位',
  carrier_enterprise_id: '运营商企业ID',
  enterprise_name: '企业名称',
  cert_type: '单位证件类型',
  cert_number: '单位证件号码',
  app_platform_name: 'APP/平台名称',
  group_code: '集团编码',
  responsible_name: '责任人姓名',
  responsible_cert_type: '责任人证件类型',
  responsible_cert_number: '责任人证件号码',
  responsible_phone: '责任人手机号',
  handler_name: '经办人姓名',
  handler_cert_type: '经办人证件类型',
  handler_cert_number: '经办人证件号码',
  handler_phone: '经办人手机号',
  diversion_short_link: '引流短链',
  link_address: '引流短链',
  diversion_long_link: '引流长链',
  trademark_uniqueness_proof: '商标唯一性举证',
  other_proof: '其他证明图片',
}

function getFieldLabel(name: string): string {
  return FIELD_LABEL_MAP[name] || name
}

export function FilingCreatePage() {
  const navigate = useNavigate()
  const { has } = usePermissions()
  const [step, setStep] = useState<Step>(1)
  const [library, setLibrary] = useState<'primary' | 'backup'>('primary')

  // Step 1 state
  const [qualPage, setQualPage] = useState(1)
  const [qualSearch, setQualSearch] = useState('')
  const [importerId, setImporterId] = useState('')
  const [selectingImporter, setSelectingImporter] = useState(false)
  const [selectedRows, setSelectedRows] = useState<RowSelectionState>({})

  // Step 2 state (port selection)
  const [portSearch, setPortSearch] = useState('')
  const [portCarrierFilter, setPortCarrierFilter] = useState<string>('__all__')
  const [selectedPortIds, setSelectedPortIds] = useState<
    Record<string, boolean>
  >({})
  const [expandedGroups, setExpandedGroups] = useState<Record<string, boolean>>(
    {}
  )

  // Step 3 state (configure sub-port range)
  const [subPortRangeStart, setSubPortRangeStart] = useState('100001')
  const [subPortRangeEnd, setSubPortRangeEnd] = useState('199999')
  const [allocationMode, setAllocationMode] = useState<AllocationMode>('random')
  const [fixedSuffix, setFixedSuffix] = useState('')
  const [selectedRuleId, setSelectedRuleId] = useState('')
  const [saveRuleOpen, setSaveRuleOpen] = useState(false)
  const [saveRuleName, setSaveRuleName] = useState('')
  const [saveRuleCarrier, setSaveRuleCarrier] = useState('')

  // Step 4 state (configure export)
  const [exportGroupId, setExportGroupId] = useState<string>('')
  const [groupByField, setGroupByField] = useState<string>('__none__')
  const [taskName, setTaskName] = useState('')
  const [exportOverrides, setExportOverrides] = useState<Record<string, { port_type?: string; usage_category?: string; specific_usage?: string; sms_template_content?: string }>>({})
  const [templateFillEmptyOnly, setTemplateFillEmptyOnly] = useState(false)
  const [fillOptionsOpen, setFillOptionsOpen] = useState(false)
  const [fillField, setFillField] = useState<FillField>('specific_usage')
  const [fillValue, setFillValue] = useState('')
  const [editingFillId, setEditingFillId] = useState<string | undefined>()

  // Fetch qualifications
  const { data: qualData } = useQuery({
    queryKey: [
      'qualifications',
      { page: qualPage, page_size: 10, sms_signature: qualSearch || undefined, imported_by_id: importerId || undefined, library },
    ],
    queryFn: () =>
      getQualifications({
        page: qualPage,
        page_size: 10,
        sms_signature: qualSearch || undefined,
        imported_by_id: importerId || undefined,
        library,
      }),
  })
  const { data: importers = [] } = useQuery({ queryKey: ['qualification-importers'], queryFn: getQualificationImporters })
  const { data: fillOptions = [] } = useQuery({ queryKey: ['filing-fill-options'], queryFn: getFilingFillOptions })

  // Fetch export groups
  const {
    data: exportGroupsData,
    isLoading: exportGroupsLoading,
    isError: exportGroupsError,
  } = useQuery({
    queryKey: ['export-groups'],
    queryFn: () => getExportGroups(),
  })

  // Fetch saved sub-port generation rules
  const { data: subPortRules } = useQuery({
    queryKey: ['sub-port-rules'],
    queryFn: getSubPortRules,
  })

  // Fetch all ports for selection (small dataset, < 100 rows)
  const { data: portData } = useQuery({
    queryKey: ['port-info-all'],
    queryFn: () => getPortInfos({ page: 1, page_size: 500 }),
  })

  const allPorts: PortInfo[] = useMemo(
    () => portData?.data ?? [],
    [portData?.data]
  )

  const queryClient = useQueryClient()
  const saveFillOption = useMutation({
    mutationFn: () => saveFilingFillOption({ field_name: fillField, value: fillValue.trim() }, editingFillId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['filing-fill-options'] })
      setFillValue(''); setEditingFillId(undefined)
      toast.success('填充选项已保存')
    },
    onError: () => toast.error('填充选项保存失败'),
  })
  const removeFillOption = useMutation({
    mutationFn: deleteFilingFillOption,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['filing-fill-options'] })
      toast.success('填充选项已删除')
    },
    onError: () => toast.error('填充选项删除失败'),
  })
  const createMutation = useCreateFilingTask()

  const saveRuleMutation = useMutation({
    mutationFn: (payload: {
      name: string
      mode: SubPortRuleMode
      config: Record<string, unknown>
      carrier?: string
    }) => createSubPortRule(payload),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['sub-port-rules'] })
      toast.success('规则保存成功')
      setSaveRuleOpen(false)
      setSaveRuleName('')
      setSaveRuleCarrier('')
    },
    onError: () => toast.error('规则保存失败'),
  })

  // Get selected qualification IDs from stable row ids, not current-page row indices.
  const qualifications = qualData?.data ?? []
  const selectedIds = useMemo(() => {
    return Object.entries(selectedRows)
      .filter(([, selected]) => selected)
      .map(([id]) => id)
  }, [selectedRows])

  const [signatureImportOpen, setSignatureImportOpen] = useState(false)

  const selectedExportGroup = exportGroupsData?.data?.find(
    (g: ExportGroup) => g.id === exportGroupId
  )

  // Field options for group_by_field from the selected export group's fields
  const groupByFieldOptions = useMemo(() => {
    if (!selectedExportGroup?.fields) return []
    return selectedExportGroup.fields
      .filter((f) => f.field_name.trim())
      .map((f) => ({
        value: f.field_name,
        label: `${getFieldLabel(f.field_name)} (${f.field_name})`,
      }))
  }, [selectedExportGroup])

  const qualificationColumns = useMemo<ColumnDef<QualificationInfo>[]>(
    () => [
      {
        id: 'select',
        header: ({ table }) => (
          <Checkbox
            checked={table.getIsAllPageRowsSelected()}
            onCheckedChange={(value) =>
              table.toggleAllPageRowsSelected(!!value)
            }
            aria-label='全选'
          />
        ),
        cell: ({ row }) => (
          <Checkbox
            checked={row.getIsSelected()}
            onCheckedChange={(value) => row.toggleSelected(!!value)}
            aria-label='选择行'
          />
        ),
        enableSorting: false,
      },
      { accessorKey: 'enterprise_name', header: '企业名称' },
      { accessorKey: 'imported_by_name', header: '导入人', cell: ({ getValue }) => getValue() || '历史数据' },
      {
        accessorKey: 'legal_representative_name',
        header: '法人',
        cell: ({ getValue }) => getValue() || '-',
      },
      {
        accessorKey: 'sms_signature',
        header: '短信签名',
        cell: ({ getValue }) => getValue() || '-',
      },
      {
        accessorKey: 'handler_name',
        header: '经办人',
        cell: ({ getValue }) => getValue() || '-',
      },
    ],
    []
  )

  // Step 2 only selects main ports (sub_port_number is null)
  const portsForSelection = useMemo(
    () => allPorts.filter((p) => !p.sub_port_number),
    [allPorts]
  )

  // Group main ports by main_port_number
  const portGroups = useMemo(() => {
    const groups: Record<string, PortInfo[]> = {}
    for (const p of portsForSelection) {
      const key = p.main_port_number
      if (!groups[key]) groups[key] = []
      groups[key].push(p)
    }
    // Sort each group: main port (sub_port_number is null/empty) first, then by sub_port_number
    for (const key of Object.keys(groups)) {
      groups[key].sort((a, b) => {
        const aSub = a.sub_port_number || ''
        const bSub = b.sub_port_number || ''
        if (aSub === '' && bSub !== '') return -1
        if (bSub === '' && aSub !== '') return 1
        return aSub.localeCompare(bSub)
      })
    }
    return groups
  }, [portsForSelection])

  const carrierOptions = useMemo(() => {
    const set = new Set<string>()
    for (const p of portsForSelection) {
      const carrier = p.carrier?.trim()
      if (carrier) set.add(carrier)
    }
    return Array.from(set).sort()
  }, [portsForSelection])

  const filteredGroups = useMemo(() => {
    const result: Record<string, PortInfo[]> = {}
    const search = portSearch.trim().toLowerCase()
    for (const [key, ports] of Object.entries(portGroups)) {
      if (
        portCarrierFilter !== '__all__' &&
        !ports.some((p) => p.carrier === portCarrierFilter)
      )
        continue
      if (search) {
        const matched = ports.some(
          (p) =>
            p.main_port_number.toLowerCase().includes(search) ||
            (p.sub_port_number || '').toLowerCase().includes(search) ||
            key.toLowerCase().includes(search)
        )
        if (!matched) continue
      }
      result[key] = ports
    }
    return result
  }, [portGroups, portCarrierFilter, portSearch])

  const selectedPortIdList = useMemo(
    () =>
      Object.entries(selectedPortIds)
        .filter(([, v]) => v)
        .map(([id]) => id),
    [selectedPortIds]
  )
  const selectedCarriers = useMemo(() => Array.from(new Set(
    selectedPortIdList.map((id) => allPorts.find((port) => port.id === id)?.carrier).filter((carrier): carrier is string => !!carrier)
  )), [selectedPortIdList, allPorts])

  const selectedGroupCount = useMemo(() => {
    const set = new Set<string>()
    for (const id of selectedPortIdList) {
      const p = allPorts.find((x) => x.id === id)
      if (p) set.add(p.main_port_number)
    }
    return set.size
  }, [selectedPortIdList, allPorts])

  function groupSelectionState(
    _key: string,
    ports: PortInfo[]
  ): 'none' | 'partial' | 'all' {
    const selectedCount = ports.filter((p) => selectedPortIds[p.id]).length
    if (selectedCount === 0) return 'none'
    if (selectedCount === ports.length) return 'all'
    return 'partial'
  }

  function toggleGroup(key: string, ports: PortInfo[]) {
    const state = groupSelectionState(key, ports)
    setSelectedPortIds((prev) => {
      const next = { ...prev }
      const shouldSelect = state !== 'all'
      for (const p of ports) next[p.id] = shouldSelect
      return next
    })
  }

  function togglePort(id: string) {
    setSelectedPortIds((prev) => {
      const next = { ...prev }
      next[id] = !next[id]
      return next
    })
  }

  function toggleGroupExpanded(key: string) {
    setExpandedGroups((prev) => ({ ...prev, [key]: !prev[key] }))
  }

  const estimatedRows =
    allocationMode === 'qualification_only'
      ? selectedIds.length
      : selectedIds.length * selectedPortIdList.length

  const handleSignatureImport = (matchedIds: string[]) => {
    setSelectedRows((prev) => {
      const next = { ...prev }
      matchedIds.forEach((id) => {
        next[id] = true
      })
      return next
    })
  }

  // 已选端口的公共运营商（用于保存规则时预填）
  const commonCarrier = useMemo(() => {
    const carriers = [
      ...new Set(
        selectedPortIdList
          .map((id) => allPorts.find((p) => p.id === id)?.carrier)
          .filter(Boolean)
      ),
    ]
    return carriers.length === 1 ? (carriers[0] as string) : ''
  }, [selectedPortIdList, allPorts])

  const handleSelectRule = (id: string) => {
    setSelectedRuleId(id)
    const rule = subPortRules?.find((r: SubPortGenerationRule) => r.id === id)
    if (!rule) return
    setAllocationMode(rule.mode as SubPortRuleMode)
    if (rule.mode === 'fixed_suffix') {
      setFixedSuffix(String(rule.config?.suffix ?? ''))
    } else {
      const start = rule.config?.range_start
      const end = rule.config?.range_end
      if (start !== undefined && start !== null)
        setSubPortRangeStart(String(start))
      if (end !== undefined && end !== null) setSubPortRangeEnd(String(end))
    }
  }

  const handleClearRule = () => {
    setSelectedRuleId('')
  }

  const handleSaveRule = () => {
    if (!saveRuleName.trim()) return
    if (allocationMode === 'qualification_only') return
    saveRuleMutation.mutate({
      name: saveRuleName.trim(),
      mode: allocationMode,
      config:
        allocationMode === 'fixed_suffix'
          ? { suffix: fixedSuffix.trim() }
          : {
              range_start: Number(subPortRangeStart),
              range_end: Number(subPortRangeEnd),
            },
      carrier: saveRuleCarrier.trim() || undefined,
    })
  }

  const handleCreate = () => {
    if (!exportGroupId) {
      toast.error('请选择导出字段组')
      return
    }
    createMutation.mutate(
      {
        qualification_ids: selectedIds,
        library,
        port_ids:
          allocationMode === 'qualification_only' ? [] : selectedPortIdList,
        export_group_id: exportGroupId,
        export_overrides: Object.fromEntries(
          selectedCarriers
            .filter((carrier) => Object.values(exportOverrides[carrier] ?? {}).some(Boolean))
            .map((carrier) => [carrier, exportOverrides[carrier]])
        ),
        template_fill_empty_only: templateFillEmptyOnly,
        group_by_field:
          groupByField === '__none__' ? undefined : groupByField || undefined,
        task_name: taskName.trim() || undefined,
        auto_allocate_sub_ports: allocationMode !== 'qualification_only',
        sub_port_range_start:
          allocationMode === 'qualification_only'
            ? undefined
            : Number(subPortRangeStart),
        sub_port_range_end:
          allocationMode === 'qualification_only'
            ? undefined
            : Number(subPortRangeEnd),
        allocation_mode: allocationMode,
        fixed_suffix:
          allocationMode === 'fixed_suffix'
            ? fixedSuffix.trim() || undefined
            : undefined,
      },
      {
        onSuccess: (task) => {
          toast.success('报备任务创建成功', {
            description: task.download_url ? '点击下载导出文件' : undefined,
            action: task.download_url
              ? {
                  label: '下载',
                  onClick: () => window.open(task.download_url!, '_blank'),
                }
              : undefined,
          })
          navigate({ to: '/filing-management' })
        },
        onError: (err) => {
          const detail = (err as { response?: { data?: { detail?: unknown } } })
            ?.response?.data?.detail
          toast.error(
            typeof detail === 'string' && detail ? detail : '创建报备任务失败'
          )
        },
      }
    )
  }

  if (!has('filing:write')) {
    return (
      <>
        <Header fixed>
          <Search />
          <div className='ml-auto flex items-center space-x-4'>
            <ThemeSwitch />
            <ProfileDropdown />
          </div>
        </Header>
        <Main>
          <p className='text-muted-foreground py-16 text-center text-sm'>
            没有创建报备任务的权限，请联系管理员分配
          </p>
        </Main>
      </>
    )
  }

  return (
    <>
      <Header fixed>
        <Search />
        <div className='ml-auto flex items-center space-x-4'>
          <ThemeSwitch />
          <ProfileDropdown />
        </div>
      </Header>

      <Main>
        <div className='mb-2 flex flex-wrap items-center justify-between space-y-2'>
          <div className='flex items-center gap-4'>
            <Button
              variant='ghost'
              size='icon'
              onClick={() => navigate({ to: '/filing-management' })}
            >
              <ArrowLeft className='h-4 w-4' />
            </Button>
            <div>
              <h2 className='text-2xl font-bold tracking-tight'>新建报备</h2>
              <p className='text-muted-foreground'>
                选择资质、配置导出参数并生成报备任务
              </p>
            </div>
          </div>
        </div>

        <div className='space-y-6'>
          {/* Step indicator */}
          <div className='flex items-center gap-2'>
            {([1, 2, 3, 4, 5] as Step[]).map((s, i) => (
              <div key={s} className='flex items-center gap-2'>
                <div
                  className={`flex h-8 w-8 items-center justify-center rounded-full text-sm font-medium ${
                    step >= s
                      ? 'bg-primary text-primary-foreground'
                      : 'bg-muted text-muted-foreground'
                  }`}
                >
                  {step > s ? '✓' : s}
                </div>
                <span
                  className={`text-sm ${step >= s ? 'font-medium' : 'text-muted-foreground'}`}
                >
                  {s === 1
                    ? '选择资质'
                    : s === 2
                      ? '选择主端口'
                      : s === 3
                        ? '生成模式'
                        : s === 4
                          ? '配置导出'
                          : '确认生成'}
                </span>
                {i < 4 && <div className='bg-border mx-2 h-px w-8' />}
              </div>
            ))}
          </div>

          {/* Step 1: Select qualifications */}
          {step === 1 && (
            <Card>
              <CardHeader>
                <CardTitle>选择资质</CardTitle>
              </CardHeader>
              <CardContent className='space-y-4'>
                <div className='flex items-center gap-3'>
                  <Label>资质库</Label>
                  <Select value={library} onValueChange={(value: 'primary' | 'backup') => {
                    setLibrary(value)
                    setSelectedRows({})
                    setQualPage(1)
                  }}>
                    <SelectTrigger className='w-40'><SelectValue /></SelectTrigger>
                    <SelectContent>
                      <SelectItem value='primary'>主资质库</SelectItem>
                      <SelectItem value='backup'>备用资质库</SelectItem>
                    </SelectContent>
                  </Select>
                </div>
                <div className='flex items-center gap-3'>
                  <Input
                    placeholder='搜索签名'
                    value={qualSearch}
                    onChange={(e) => {
                      setQualSearch(e.target.value)
                      setQualPage(1)
                    }}
                    className='w-64'
                  />
                  <Select value={importerId || '__all__'} onValueChange={(value) => { setImporterId(value === '__all__' ? '' : value); setSelectedRows({}); setQualPage(1) }}>
                    <SelectTrigger className='w-40'><SelectValue placeholder='选择导入人' /></SelectTrigger>
                    <SelectContent><SelectItem value='__all__'>全部导入人</SelectItem>{importers.map((item) => <SelectItem key={item.id} value={item.id}>{item.name}</SelectItem>)}</SelectContent>
                  </Select>
                  {importerId && <Button variant='outline' size='sm' disabled={selectingImporter} onClick={async () => {
                    setSelectingImporter(true)
                    try {
                      const ids = await getQualificationIdsByImporter(importerId, library)
                      setSelectedRows(Object.fromEntries(ids.map((id) => [id, true])))
                      toast.success(`已选中该导入人的 ${ids.length} 条资质`)
                    } catch {
                      toast.error('选择资质失败')
                    } finally {
                      setSelectingImporter(false)
                    }
                  }}>选中该导入人全部资质</Button>}
                  <span className='text-muted-foreground text-sm'>
                    已选 {selectedIds.length} 个资质
                  </span>
                  <Button
                    variant='outline'
                    size='sm'
                    onClick={() => setSignatureImportOpen(true)}
                  >
                    <Upload className='mr-2 h-4 w-4' />
                    批量导入签名
                  </Button>
                </div>
                <DataTable
                  columns={qualificationColumns}
                  data={qualifications}
                  page={qualPage}
                  pageSize={10}
                  total={qualData?.total ?? 0}
                  onPageChange={setQualPage}
                  enableRowSelection
                  rowSelection={selectedRows}
                  onRowSelectionChange={setSelectedRows}
                  getRowId={(row) => row.id}
                />
                <div className='flex justify-end'>
                  <Button
                    onClick={() => setStep(2)}
                    disabled={selectedIds.length === 0}
                  >
                    下一步 <ArrowRight className='ml-2 h-4 w-4' />
                  </Button>
                </div>
              </CardContent>
            </Card>
          )}

          {/* Step 2: Select main ports */}
          {step === 2 && (
            <Card>
              <CardHeader>
                <CardTitle>选择主端口</CardTitle>
              </CardHeader>
              <CardContent className='space-y-4'>
                <div className='flex flex-wrap items-center gap-3'>
                  <Input
                    placeholder='搜索端口号'
                    value={portSearch}
                    onChange={(e) => setPortSearch(e.target.value)}
                    className='w-64'
                  />
                  <Select
                    value={portCarrierFilter}
                    onValueChange={setPortCarrierFilter}
                  >
                    <SelectTrigger className='w-40'>
                      <SelectValue placeholder='全部运营商' />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value='__all__'>全部运营商</SelectItem>
                      {carrierOptions.map((c) => (
                        <SelectItem key={c} value={c}>
                          {c}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                  <span className='text-muted-foreground text-sm'>
                    已选 {selectedGroupCount} 个主端口 /{' '}
                    {selectedPortIdList.length} 行，可不选端口后选择仅导出资质
                  </span>
                </div>

                <div className='rounded-lg border'>
                  <div className='max-h-[480px] overflow-auto'>
                    {Object.keys(filteredGroups).length === 0 ? (
                      <div className='text-muted-foreground p-8 text-center text-sm'>
                        没有匹配的端口
                      </div>
                    ) : (
                      <table className='w-full text-sm'>
                        <tbody>
                          {Object.entries(filteredGroups).map(
                            ([key, ports]) => {
                              const state = groupSelectionState(key, ports)
                              const expanded = expandedGroups[key] ?? false
                              return (
                                <Fragment key={key}>
                                  <tr
                                    className='bg-muted/30 hover:bg-muted/50 cursor-pointer border-b'
                                    onClick={() => toggleGroupExpanded(key)}
                                  >
                                    <td className='w-10 p-3'>
                                      <Checkbox
                                        checked={
                                          state === 'all'
                                            ? true
                                            : state === 'partial'
                                              ? 'indeterminate'
                                              : false
                                        }
                                        onCheckedChange={() =>
                                          toggleGroup(key, ports)
                                        }
                                        onClick={(e) => e.stopPropagation()}
                                        aria-label={`全选主端口 ${key}`}
                                      />
                                    </td>
                                    <td className='p-3 font-medium'>
                                      <div className='flex items-center gap-2'>
                                        {expanded ? (
                                          <ChevronDown className='h-4 w-4' />
                                        ) : (
                                          <ChevronRight className='h-4 w-4' />
                                        )}
                                        {key}
                                      </div>
                                    </td>
                                    <td className='text-muted-foreground p-3 text-right'>
                                      {
                                        ports.filter(
                                          (p) => selectedPortIds[p.id]
                                        ).length
                                      }
                                      /{ports.length}
                                    </td>
                                  </tr>
                                  {expanded &&
                                    ports.map((p) => (
                                      <tr
                                        key={p.id}
                                        className='hover:bg-accent/30 border-b last:border-0'
                                      >
                                        <td className='w-10 p-3 pl-8'>
                                          <Checkbox
                                            checked={!!selectedPortIds[p.id]}
                                            onCheckedChange={() =>
                                              togglePort(p.id)
                                            }
                                            aria-label={`选择端口 ${p.sub_port_number || '主端口'}`}
                                          />
                                        </td>
                                        <td className='p-3'>
                                          <div className='flex items-center gap-3'>
                                            <span className='font-mono'>
                                              {p.sub_port_number || '—'}
                                            </span>
                                            <span className='text-muted-foreground text-xs'>
                                              {p.carrier} · {p.province || '-'}{' '}
                                              · {p.city || '-'} ·{' '}
                                              {p.port_type || '-'}
                                            </span>
                                          </div>
                                        </td>
                                        <td />
                                      </tr>
                                    ))}
                                </Fragment>
                              )
                            }
                          )}
                        </tbody>
                      </table>
                    )}
                  </div>
                </div>

                <div className='flex justify-between'>
                  <Button variant='outline' onClick={() => setStep(1)}>
                    <ArrowLeft className='mr-2 h-4 w-4' /> 上一步
                  </Button>
                  <Button onClick={() => setStep(3)}>
                    下一步 <ArrowRight className='ml-2 h-4 w-4' />
                  </Button>
                </div>
              </CardContent>
            </Card>
          )}

          {/* Step 3: Configure generation mode */}
          {step === 3 && (
            <Card>
              <CardHeader>
                <CardTitle>配置生成模式</CardTitle>
              </CardHeader>
              <CardContent className='space-y-4'>
                <div className='flex items-end gap-3'>
                  <div className='flex flex-col gap-1'>
                    <label className='text-muted-foreground text-sm'>
                      已保存规则
                    </label>
                    <Select
                      value={selectedRuleId}
                      onValueChange={handleSelectRule}
                    >
                      <SelectTrigger className='w-64'>
                        <SelectValue placeholder='选择已有规则（可选）' />
                      </SelectTrigger>
                      <SelectContent>
                        {subPortRules?.map((r: SubPortGenerationRule) => (
                          <SelectItem key={r.id} value={r.id}>
                            {r.carrier ? `${r.name}（${r.carrier}）` : r.name}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  </div>
                  <Button
                    variant='outline'
                    size='sm'
                    onClick={handleClearRule}
                    disabled={!selectedRuleId}
                  >
                    <X className='mr-2 h-4 w-4' />
                    取消选择
                  </Button>
                  <Button
                    variant='outline'
                    size='sm'
                    onClick={() => {
                      setSaveRuleCarrier(commonCarrier)
                      setSaveRuleOpen(true)
                    }}
                    disabled={allocationMode === 'qualification_only'}
                  >
                    保存为规则
                  </Button>
                </div>

                <div className='space-y-2'>
                  <Label>生成模式</Label>
                  <Select
                    value={allocationMode}
                    onValueChange={(v) =>
                      setAllocationMode(v as AllocationMode)
                    }
                  >
                    <SelectTrigger className='w-64'>
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value='random'>范围内随机生成</SelectItem>
                      <SelectItem value='sequential'>范围内顺序生成</SelectItem>
                      <SelectItem value='fixed_suffix'>固定后缀生成</SelectItem>
                      <SelectItem value='qualification_only'>
                        无需子端口，仅导出资质
                      </SelectItem>
                    </SelectContent>
                  </Select>
                </div>

                {allocationMode === 'qualification_only' ? (
                  <div className='bg-muted/40 text-muted-foreground rounded-md border p-3 text-sm'>
                    将只导出已选资质信息，不分配子端口，也不消耗子端口资源。
                  </div>
                ) : allocationMode === 'fixed_suffix' ? (
                  <div className='space-y-2'>
                    <Label>固定后缀</Label>
                    <Input
                      value={fixedSuffix}
                      onChange={(e) => setFixedSuffix(e.target.value)}
                      className='w-40'
                      placeholder='例如: 95598'
                    />
                  </div>
                ) : (
                  <>
                    <div className='flex items-end gap-3'>
                      <div className='flex flex-col gap-1'>
                        <label className='text-muted-foreground text-sm'>
                          起始号码
                        </label>
                        <Input
                          value={subPortRangeStart}
                          onChange={(e) => setSubPortRangeStart(e.target.value)}
                          className='w-40'
                          placeholder='100001'
                        />
                      </div>
                      <span className='text-muted-foreground pb-2'>-</span>
                      <div className='flex flex-col gap-1'>
                        <label className='text-muted-foreground text-sm'>
                          结束号码
                        </label>
                        <Input
                          value={subPortRangeEnd}
                          onChange={(e) => setSubPortRangeEnd(e.target.value)}
                          className='w-40'
                          placeholder='199999'
                        />
                      </div>
                    </div>

                    {selectedPortIdList.length > 0 && (
                      <RangeAvailability
                        mainPortNumbers={
                          selectedPortIdList
                            .map(
                              (id) =>
                                allPorts.find((p) => p.id === id)
                                  ?.main_port_number
                            )
                            .filter(Boolean) as string[]
                        }
                        rangeStart={Number(subPortRangeStart) || 0}
                        rangeEnd={Number(subPortRangeEnd) || 0}
                        needCount={selectedIds.length}
                      />
                    )}
                  </>
                )}

                <div className='bg-muted/50 rounded p-3 text-sm'>
                  {allocationMode === 'qualification_only'
                    ? `预计导出 ${estimatedRows} 行资质`
                    : `预计生成 ${selectedIds.length * selectedGroupCount} 个子端口（资质 ${selectedIds.length} × 主端口 ${selectedGroupCount}）`}
                </div>

                {/* 子端口号预览 */}
                {allocationMode !== 'qualification_only' && (
                  <div className='mt-4 rounded border p-3 text-sm'>
                    <h4 className='mb-2 font-medium'>子端口号预览</h4>
                    {selectedPortIdList.map((id) => {
                      const p = allPorts.find((x) => x.id === id)
                      if (!p) return null
                      return (
                        <div
                          key={p.id}
                          className='text-muted-foreground flex gap-4'
                        >
                          <span>主端口号: {p.main_port_number}</span>
                          <span>
                            子端口扩展码: {p.sub_port_number || '(自动生成)'}
                          </span>
                          <span>
                            短信子端口号: {p.main_port_number}
                            {p.sub_port_number || 'XXXXXX'}
                          </span>
                        </div>
                      )
                    })}
                  </div>
                )}

                <div className='flex justify-between'>
                  <Button variant='outline' onClick={() => setStep(2)}>
                    <ArrowLeft className='mr-2 h-4 w-4' /> 上一步
                  </Button>
                  <Button
                    onClick={() => setStep(4)}
                    disabled={
                      allocationMode === 'qualification_only'
                        ? false
                        : selectedPortIdList.length === 0 ||
                          (allocationMode === 'fixed_suffix'
                            ? !fixedSuffix.trim()
                            : !/^\d+$/.test(subPortRangeStart) ||
                              !/^\d+$/.test(subPortRangeEnd) ||
                              Number(subPortRangeStart) >
                                Number(subPortRangeEnd))
                    }
                  >
                    下一步 <ArrowRight className='ml-2 h-4 w-4' />
                  </Button>
                </div>
              </CardContent>
            </Card>
          )}

          {/* Step 4: Configure export */}
          {step === 4 && (
            <Card>
              <CardHeader>
                <CardTitle>配置导出</CardTitle>
              </CardHeader>
              <CardContent className='space-y-6'>
                <div className='space-y-2'>
                  <label className='text-sm font-medium'>导出字段组 *</label>
                  {exportGroupsLoading ? (
                    <Skeleton className='h-10 w-full max-w-sm' />
                  ) : exportGroupsError ? (
                    <p className='text-destructive text-sm'>
                      加载导出字段组失败，请刷新重试
                    </p>
                  ) : (
                    <Select
                      value={exportGroupId}
                      onValueChange={(v) => {
                        setExportGroupId(v)
                        setGroupByField('__none__')
                      }}
                    >
                      <SelectTrigger className='w-full max-w-sm'>
                        <SelectValue placeholder='选择导出字段组' />
                      </SelectTrigger>
                      <SelectContent>
                        {(exportGroupsData?.data ?? []).map(
                          (g: ExportGroup) => (
                            <SelectItem key={g.id} value={g.id}>
                              {g.name}
                            </SelectItem>
                          )
                        )}
                      </SelectContent>
                    </Select>
                  )}
                </div>

                <div className='space-y-2'>
                  <label className='text-sm font-medium'>
                    任务名称（可选）
                  </label>
                  <Input
                    placeholder='留空则自动生成'
                    value={taskName}
                    onChange={(e) => setTaskName(e.target.value)}
                    className='w-full max-w-sm'
                  />
                </div>

                {allocationMode !== 'qualification_only' && selectedCarriers.map((carrier) => {
                  const values = exportOverrides[carrier] ?? {}
                  const setValue = (field: 'port_type' | FillField, value: string) =>
                    setExportOverrides((prev) => ({
                      ...prev,
                      [carrier]: {
                        ...prev[carrier],
                        [field]: value,
                        ...(field === 'port_type' && value.match(/^[ABC]_/) && !prev[carrier]?.usage_category?.startsWith(value[0])
                          ? { usage_category: '' } : {}),
                      },
                    }))
                  const portTypes = carrier.includes('联通')
                    ? ['A_商业性', 'B_业务管理和服务类', 'C_公益性']
                    : carrier.includes('电信')
                      ? ['普通短信端口', '5G消息端口']
                      : []
                  const usageCategories = carrier.includes('联通')
                    ? fillOptions.filter((item) => item.field_name === 'usage_category').map((item) => item.value)
                    : []
                  const visibleUsageCategories = values.port_type?.match(/^[ABC]_/) ? usageCategories.filter((item) => item.startsWith(values.port_type![0])) : usageCategories
                  return (
                    <div key={carrier} className='space-y-3 rounded-md border p-4'>
                      <p className='font-medium'>{carrier}导出填充（选填）</p>
                      {has('filing:write') && <Button type='button' variant='outline' size='sm' onClick={() => setFillOptionsOpen(true)}>管理填充选项</Button>}
                      <div className='grid gap-3 sm:grid-cols-2'>
                        <div className='space-y-1'>
                          <Label>端口类型</Label>
                          {portTypes.length ? (
                            <Select value={values.port_type || '__none__'} onValueChange={(value) => setValue('port_type', value === '__none__' ? '' : value)}>
                              <SelectTrigger><SelectValue /></SelectTrigger>
                              <SelectContent>
                                <SelectItem value='__none__'>使用记录原值</SelectItem>
                                {portTypes.map((item) => <SelectItem key={item} value={item}>{item}</SelectItem>)}
                              </SelectContent>
                            </Select>
                          ) : <Input placeholder='填写端口类型' value={values.port_type || ''} onChange={(e) => setValue('port_type', e.target.value)} />}
                        </div>
                        <div className='space-y-1'>
                          <Label>用途类别</Label>
                          {visibleUsageCategories.length ? (
                            <Select value={values.usage_category || '__none__'} onValueChange={(value) => setValue('usage_category', value === '__none__' ? '' : value)}>
                              <SelectTrigger><SelectValue /></SelectTrigger>
                              <SelectContent>
                                <SelectItem value='__none__'>不填充</SelectItem>
                                {visibleUsageCategories.map((item) => <SelectItem key={item} value={item}>{item}</SelectItem>)}
                              </SelectContent>
                            </Select>
                          ) : <Input placeholder='填写用途类别' value={values.usage_category || ''} onChange={(e) => setValue('usage_category', e.target.value)} />}
                        </div>
                        {(['specific_usage', 'sms_template_content'] as const).map((field) => (
                          <div key={field} className='space-y-1'>
                            <Label>{field === 'specific_usage' ? '具体用途' : '短信模板内容'}</Label>
                            <Select value={values[field] || '__none__'} onValueChange={(value) => setValue(field, value === '__none__' ? '' : value)}>
                              <SelectTrigger><SelectValue placeholder='不填充' /></SelectTrigger>
                              <SelectContent>
                                <SelectItem value='__none__'>使用资质原值</SelectItem>
                                {fillOptions.filter((item) => item.field_name === field).map((item) => <SelectItem key={item.id} value={item.value}>{item.value}</SelectItem>)}
                              </SelectContent>
                            </Select>
                          </div>
                        ))}
                      </div>
                    </div>
                  )
                })}

                <label className='flex items-center gap-2 text-sm'>
                  <Checkbox checked={templateFillEmptyOnly} onCheckedChange={(checked) => setTemplateFillEmptyOnly(checked === true)} />
                  仅填充资质原值为空处（短信模板内容）
                </label>

                <div className='space-y-2'>
                  <label className='text-sm font-medium'>
                    分组排序字段（可选）
                  </label>
                  <Select
                    value={groupByField}
                    onValueChange={setGroupByField}
                    disabled={!exportGroupId}
                  >
                    <SelectTrigger className='w-full max-w-sm'>
                      <SelectValue placeholder='不分组' />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value='__none__'>不分组</SelectItem>
                      {groupByFieldOptions.map((opt) => (
                        <SelectItem key={opt.value} value={opt.value}>
                          {opt.label}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>

                <div className='flex justify-between'>
                  <Button variant='outline' onClick={() => setStep(3)}>
                    <ArrowLeft className='mr-2 h-4 w-4' /> 上一步
                  </Button>
                  <Button onClick={() => setStep(5)} disabled={!exportGroupId}>
                    下一步 <ArrowRight className='ml-2 h-4 w-4' />
                  </Button>
                </div>
              </CardContent>
            </Card>
          )}

          {/* Step 5: Confirm */}
          {step === 5 && (
            <Card>
              <CardHeader>
                <CardTitle>确认生成</CardTitle>
              </CardHeader>
              <CardContent className='space-y-6'>
                <div className='bg-muted/50 grid grid-cols-2 gap-4 rounded-lg p-4'>
                  <div>
                    <span className='text-muted-foreground text-sm'>
                      选中资质数
                    </span>
                    <p className='text-xl font-bold'>{selectedIds.length}</p>
                  </div>
                  <div>
                    <span className='text-muted-foreground text-sm'>
                      端口数量
                    </span>
                    <p className='text-xl font-bold'>
                      {allocationMode === 'qualification_only'
                        ? 0
                        : selectedPortIdList.length}
                    </p>
                  </div>
                  <div>
                    <span className='text-muted-foreground text-sm'>
                      导出字段组
                    </span>
                    <p className='text-lg font-medium'>
                      {selectedExportGroup?.name ?? '-'}
                    </p>
                  </div>
                  <div>
                    <span className='text-muted-foreground text-sm'>
                      分组字段
                    </span>
                    <p className='text-lg font-medium'>
                      {groupByField && groupByField !== '__none__'
                        ? getFieldLabel(groupByField)
                        : '无'}
                    </p>
                  </div>
                  <div>
                    <span className='text-muted-foreground text-sm'>
                      任务名称
                    </span>
                    <p className='text-lg font-medium'>
                      {taskName || '（自动生成）'}
                    </p>
                  </div>
                  <div className='col-span-2'>
                    <span className='text-muted-foreground text-sm'>
                      {allocationMode === 'qualification_only'
                        ? '预计行数（资质）'
                        : '预计行数（资质 × 端口）'}
                    </span>
                    <p className='text-xl font-bold'>
                      {estimatedRows.toLocaleString()}
                    </p>
                  </div>
                </div>

                <div className='flex justify-between'>
                  <Button variant='outline' onClick={() => setStep(4)}>
                    <ArrowLeft className='mr-2 h-4 w-4' /> 上一步
                  </Button>
                  <Button
                    onClick={handleCreate}
                    disabled={createMutation.isPending}
                  >
                    {createMutation.isPending && (
                      <Loader2 className='mr-2 h-4 w-4 animate-spin' />
                    )}
                    生成报备
                  </Button>
                </div>
              </CardContent>
            </Card>
          )}
        </div>
        <SignatureImportDialog
          library={library}
          open={signatureImportOpen}
          onOpenChange={setSignatureImportOpen}
          onConfirm={handleSignatureImport}
        />
        <Dialog open={fillOptionsOpen} onOpenChange={setFillOptionsOpen}>
          <DialogContent className='max-h-[85vh] overflow-y-auto'>
            <DialogHeader><DialogTitle>管理报备填充选项</DialogTitle></DialogHeader>
            <div className='flex gap-2'>
              <Select value={fillField} onValueChange={(value: FillField) => { setFillField(value); setFillValue(''); setEditingFillId(undefined) }}>
                <SelectTrigger className='w-36'><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value='usage_category'>用途类别</SelectItem>
                  <SelectItem value='specific_usage'>具体用途</SelectItem>
                  <SelectItem value='sms_template_content'>短信模板内容</SelectItem>
                </SelectContent>
              </Select>
              <Input aria-label='选项内容' value={fillValue} onChange={(e) => setFillValue(e.target.value)} placeholder='填写选项内容' />
              <Button disabled={!fillValue.trim() || saveFillOption.isPending} onClick={() => saveFillOption.mutate()}>{editingFillId ? '保存' : '添加'}</Button>
            </div>
            <div className='space-y-2'>{fillOptions.filter((item) => item.field_name === fillField).map((item) => (
              <div key={item.id} className='flex items-start justify-between gap-2 border-b py-2 text-sm'>
                <span className='break-all'>{item.value}</span>
                <div className='flex shrink-0 gap-1'>
                  <Button size='sm' variant='ghost' onClick={() => { setEditingFillId(item.id); setFillValue(item.value) }}>编辑</Button>
                  <Button size='sm' variant='ghost' onClick={() => removeFillOption.mutate(item.id)}>删除</Button>
                </div>
              </div>
            ))}</div>
          </DialogContent>
        </Dialog>
        <Dialog open={saveRuleOpen} onOpenChange={setSaveRuleOpen}>
          <DialogContent className='sm:max-w-md'>
            <DialogHeader>
              <DialogTitle>保存为规则</DialogTitle>
              <DialogDescription>
                将当前生成配置保存为可复用的子端口生成规则
              </DialogDescription>
            </DialogHeader>
            <div className='space-y-4'>
              <div className='space-y-2'>
                <Label>规则名称 *</Label>
                <Input
                  value={saveRuleName}
                  onChange={(e) => setSaveRuleName(e.target.value)}
                  placeholder='例如: 移动固定后缀 95598'
                />
              </div>
              <div className='space-y-2'>
                <Label>运营商（可选）</Label>
                <Input
                  value={saveRuleCarrier}
                  onChange={(e) => setSaveRuleCarrier(e.target.value)}
                  placeholder='例如: 移动'
                />
              </div>
              <div className='bg-muted/50 space-y-1 rounded p-3 text-sm'>
                <div>
                  模式:{' '}
                  {allocationMode === 'random'
                    ? '范围内随机生成'
                    : allocationMode === 'sequential'
                      ? '范围内顺序生成'
                      : '固定后缀生成'}
                </div>
                {allocationMode === 'fixed_suffix' ? (
                  <div>固定后缀: {fixedSuffix || '-'}</div>
                ) : (
                  <div>
                    范围: {subPortRangeStart} - {subPortRangeEnd}
                  </div>
                )}
              </div>
            </div>
            <DialogFooter>
              <Button variant='outline' onClick={() => setSaveRuleOpen(false)}>
                取消
              </Button>
              <Button
                onClick={handleSaveRule}
                disabled={!saveRuleName.trim() || saveRuleMutation.isPending}
              >
                {saveRuleMutation.isPending && (
                  <Loader2 className='mr-2 h-4 w-4 animate-spin' />
                )}
                保存
              </Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      </Main>
    </>
  )
}

function RangeAvailability({
  mainPortNumbers,
  rangeStart,
  rangeEnd,
  needCount,
}: {
  mainPortNumbers: string[]
  rangeStart: number
  rangeEnd: number
  needCount: number
}) {
  const { data } = useQuery({
    queryKey: ['sub-port-availability', mainPortNumbers, rangeStart, rangeEnd],
    queryFn: () =>
      getSubPortAvailability(mainPortNumbers, rangeStart, rangeEnd),
    enabled:
      mainPortNumbers.length > 0 && rangeStart > 0 && rangeEnd > rangeStart,
  })

  if (!data) return null
  return (
    <div className='space-y-1 rounded border p-3 text-sm'>
      {mainPortNumbers.map((mpn) => {
        const info = data[mpn]
        if (!info) return null
        const insufficient = info.available < needCount
        return (
          <div key={mpn} className={insufficient ? 'text-destructive' : ''}>
            主端口 {mpn}: 可用 {info.available} / {info.total}
            {insufficient && ` (不足，需要 ${needCount})`}
          </div>
        )
      })}
    </div>
  )
}
