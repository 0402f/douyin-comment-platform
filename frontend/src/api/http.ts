import axios, { type AxiosInstance } from 'axios'
import { ElMessage } from 'element-plus'

declare module 'axios' {
  export interface AxiosRequestConfig {
    /** 为 true 时请求失败不弹全局错误提示，由调用方自行降级处理 */
    silent?: boolean
  }
}

export const http: AxiosInstance = axios.create({
  baseURL: '/api/v1',
  timeout: 20000
})

// 统一错误提示：优先取后端 detail 字段
function resolveErrorMessage(error: any): string {
  if (error?.code === 'ECONNABORTED') return '请求超时，请稍后重试'
  if (!error?.response) return '网络异常，无法连接后端服务'

  const detail = error.response.data?.detail
  if (typeof detail === 'string' && detail) return detail
  if (Array.isArray(detail) && detail.length > 0) {
    const first = detail[0]
    if (typeof first === 'string') return first
    if (first?.msg) return String(first.msg)
  }
  return `请求失败（${error.response.status}）`
}

http.interceptors.response.use(
  (response) => response,
  (error) => {
    if (!error?.config?.silent) {
      ElMessage.error(resolveErrorMessage(error))
    }
    return Promise.reject(error)
  }
)
