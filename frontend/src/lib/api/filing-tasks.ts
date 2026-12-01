import api from '../api'
import type {
  FilingTask,
  FilingTasksResponse,
  CreateFilingTaskRequest,
} from './types'

const FILE_DOWNLOAD_TIMEOUT = 5 * 60 * 1000

/**
 * 报备任务查询参数
 */
export interface FilingTaskFilters {
  page?: number
  page_size?: number
  start_date?: string
  end_date?: string
  keyword?: string
  main_port_number?: string
  sub_port_number?: string
}

/**
 * 获取报备任务列表
 */
export const getFilingTasks = async (
  params?: FilingTaskFilters
): Promise<FilingTasksResponse> => {
  const response = await api.get('/api/v1/filing-tasks', { params })
  return response.data
}

/**
 * 获取单个报备任务详情
 */
export const getFilingTask = async (id: string): Promise<FilingTask> => {
  const response = await api.get(`/api/v1/filing-tasks/${id}`)
  return response.data
}

/**
 * 创建报备任务
 */
export const createFilingTask = async (
  data: CreateFilingTaskRequest
): Promise<FilingTask> => {
  // 后端同步生成 Excel 并上传，耗时可能超过全局 10 秒超时；超时会导致前端误报失败而后端已成功。
  const response = await api.post('/api/v1/filing-tasks', data, {
    timeout: FILE_DOWNLOAD_TIMEOUT,
  })
  return response.data
}

/**
 * 删除报备任务
 */
export const deleteFilingTask = async (
  id: string
): Promise<{ message: string }> => {
  const response = await api.delete(`/api/v1/filing-tasks/${id}`)
  return response.data
}

export const batchDeleteFilingTasks = async (
  ids: string[]
): Promise<{ deleted_count: number }> => {
  const response = await api.post('/api/v1/filing-tasks/batch-delete', { ids })
  return response.data
}

/**
 * 重新生成报备任务文件（文件过期或删除后可重新生成）
 */
export async function regenerateFilingTask(id: string): Promise<void> {
  await api.post(`/api/v1/filing-tasks/${id}/regenerate`)
}

/**
 * 下载报备任务文件（blob，后端代理 MinIO）
 * 文件名优先从后端 Content-Disposition 响应头提取，其次使用传入 name，兜底 export.xlsx
 */
export const downloadFilingTaskFile = async (
  id: string,
  name?: string
): Promise<void> => {
  const response = await api.get(`/api/v1/filing-tasks/${id}/download`, {
    responseType: 'blob',
    // 报备文件可能包含大量图片，不能沿用全局 API 的 10 秒超时。
    timeout: FILE_DOWNLOAD_TIMEOUT,
  })
  // 从 Content-Disposition 响应头提取 filename
  const extension = String(response.headers['content-type'] || '').includes('application/zip') ? 'zip' : 'xlsx'
  let filename = name ? `${name}.${extension}` : `export.${extension}`
  const disposition =
    (response.headers as Record<string, string>)['content-disposition'] || ''
  const match = disposition.match(/filename\*?=(?:UTF-8'')?(.+?)(?:;|$)/i)
  if (match) {
    filename = decodeURIComponent(match[1].trim())
  }
  const url = window.URL.createObjectURL(new Blob([response.data]))
  const link = document.createElement('a')
  link.href = url
  link.setAttribute('download', filename)
  document.body.appendChild(link)
  link.click()
  link.remove()
  window.URL.revokeObjectURL(url)
}
