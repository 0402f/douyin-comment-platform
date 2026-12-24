import axios from 'axios'
import { http } from './http'
import type { HealthStatus, Overview } from '../types'

export function fetchOverview() {
  return http.get<Overview>('/stats/overview').then((res) => res.data)
}

// /health 在根路径，不经过 /api/v1，且失败时由调用方静默处理
export function fetchHealth() {
  return axios.get<HealthStatus>('/health', { timeout: 5000 }).then((res) => res.data)
}
