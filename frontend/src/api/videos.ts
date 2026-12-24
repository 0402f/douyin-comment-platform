import { http } from './http'
import type { VideoDetail } from '../types'

export function fetchVideoDetail(awemeId: string, refresh = false) {
  // 首次抓取由后端后台线程执行，接口立即返回 pending=true，前端轮询等待详情就绪
  return http
    .get<VideoDetail>(`/videos/${awemeId}`, {
      params: refresh ? { refresh: true } : undefined,
      silent: true
    })
    .then((res) => res.data)
}

export function videoCoverUrl(awemeId: string) {
  return `/api/v1/videos/${awemeId}/cover`
}
