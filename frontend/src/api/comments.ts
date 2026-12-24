import { http } from './http'
import type {
  Comment,
  CommentListQuery,
  PageResult,
  TaskCommentStat,
  Video,
  VideoListQuery
} from '../types'

export function fetchComments(params: CommentListQuery) {
  return http.get<PageResult<Comment>>('/comments', { params }).then((res) => res.data)
}

export function fetchCommentTaskSummary() {
  return http.get<TaskCommentStat[]>('/comments/task-summary').then((res) => res.data)
}

export function fetchVideos(params: VideoListQuery) {
  return http.get<PageResult<Video>>('/videos', { params }).then((res) => res.data)
}
