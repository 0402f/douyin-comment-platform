// 与后端 API 契约一一对应的类型定义

export type TargetType = 'video' | 'user' | 'keyword'
export type TaskMode = 'full' | 'incremental'
export type TaskStatus = 'pending' | 'running' | 'cooldown' | 'paused' | 'done' | 'failed' | 'verifying'
export type ShardStatus = 'pending' | 'running' | 'done' | 'failed'
export type TaskAction = 'start' | 'pause' | 'resume'
export type SortType = 'time' | 'digg'

export interface PageResult<T> {
  items: T[]
  total: number
}

export interface Shard {
  id: number
  aweme_id: string
  page_no: number
  cursor: number
  fetched: number
  total_comments: number
  status: ShardStatus
  error: string | null
}

export interface TaskItem {
  id: number
  name: string
  target_type: TargetType
  target_value: string
  mode: TaskMode
  max_pages: number
  status: TaskStatus
  priority: number
  error: string | null
  cooldown_until: string | null
  cooldown_kind: string | null
  fetch_replies: boolean
  created_at: string
  updated_at: string
  total_shards: number
  finished_shards: number
  comment_count: number
  video_total: number
  platform_total: number
  reply_total: number
  reply_done: number
}

export interface TaskDetail extends TaskItem {
  shards: Shard[]
}

export interface TaskCreatePayload {
  name: string
  target_type: TargetType
  target_value: string
  mode: TaskMode
  max_pages: number
  fetch_replies?: boolean
}

export interface TaskDeleteResult {
  task_id: number
  deleted_comments: number
  kept_comments: number
  deleted_reply_jobs: number
}

export interface TaskListQuery {
  status?: TaskStatus | ''
  page?: number
  size?: number
}

export interface Comment {
  id: number
  comment_id: string
  aweme_id: string
  parent_id: string | null
  user_id: string | null
  user_name: string | null
  user_avatar: string | null
  user_unique_id: string | null
  user_sec_uid: string | null
  user_signature: string | null
  content: string
  digg_count: number
  reply_count: number
  ip_label: string | null
  is_author: boolean
  is_hot: boolean
  reply_to_comment_id: string | null
  reply_to_user_name: string | null
  images: string | null
  sticker: string | null
  create_time: string | null
  collected_at: string
  task_names: string[]
  task_ids: number[]
  video_desc: string
  video_author: string | null
}

export interface TaskCommentStat {
  task_id: number
  task_name: string
  status: TaskStatus
  target_value: string
  video_desc: string
  aweme_ids: string[]
  total: number
  top_count: number
  reply_count: number
  updated_at: string
}

export interface CommentListQuery {
  task_id?: number
  aweme_id?: string
  q?: string
  parent_id?: string
  only_top?: boolean
  sort?: SortType
  page?: number
  size?: number
}

export interface Video {
  aweme_id: string
  desc: string
  author_name: string | null
  comment_count: number
  digg_count: number
  collected_at: string
}

export interface VideoDetail {
  aweme_id: string
  desc: string
  author_name: string | null
  author_avatar: string | null
  cover_url: string | null
  iframe_url: string | null
  duration: number
  comment_count: number
  digg_count: number
  collect_count: number
  share_count: number
  publish_time: string | null
  collected_at: string | null
  pending?: boolean
}

export interface VideoListQuery {
  page?: number
  size?: number
}

export interface TrendPoint {
  date: string
  count: number
}

export interface TopVideo {
  aweme_id: string
  desc: string
  author_name: string | null
  comment_count: number
}

export interface RecentComment {
  comment_id: string
  aweme_id: string
  content: string
  user_name: string | null
  user_avatar: string | null
  ip_label: string | null
  digg_count: number
  reply_count: number
  create_time: string | null
  video_desc: string
  task_names: string[]
  task_ids: number[]
}

export interface Overview {
  task_total: number
  running_task: number
  comment_total: number
  video_total: number
  today_comment: number
  trend: TrendPoint[]
  top_videos: TopVideo[]
  recent_comments: RecentComment[]
}

export interface HealthStatus {
  status: string
  mock: boolean
}

export interface Account {
  id: number
  nickname: string
  status: 'active' | 'frozen' | string
  risk_level: number
  has_cookie: boolean
  has_storage_state: boolean
  last_used_at: string | null
  created_at: string
}

export type LoginSessionStatus = 'pending' | 'success' | 'failed' | 'expired' | 'cancelled'

export interface VerifySession {
  session_id: string
  account_id: number
  status: 'verifying' | 'success' | 'timeout' | 'cancelled' | 'failed'
  message: string
}

export interface LoginSession {
  session_id: string
  status: LoginSessionStatus
  message: string
  qr_image: string | null
  account_id: number | null
  expires_in: number
}
