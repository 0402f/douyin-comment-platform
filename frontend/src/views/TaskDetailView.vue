<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useRoute, useRouter } from 'vue-router'
import { fetchComments } from '../api/comments'
import { deleteTask, fetchTaskDetail, runTaskAction } from '../api/tasks'
import { fetchVideoDetail, videoCoverUrl } from '../api/videos'
import type {
  Comment,
  ShardStatus,
  SortType,
  TaskAction,
  TaskDetail,
  TaskStatus,
  VideoDetail
} from '../types'

const route = useRoute()
const router = useRouter()

const taskId = computed(() => String(route.params.id))
const detail = ref<TaskDetail | null>(null)
const loading = ref(false)
const actionLoading = ref(false)
const deleteLoading = ref(false)

const video = ref<VideoDetail | null>(null)
const videoLoading = ref(false)
const videoLoaded = ref(false)
const videoError = ref(false)
const coverFailed = ref(false)
const playVisible = ref(false)
const previewAwemeId = ref('')
let videoPollTimer: number | undefined
let videoPollCount = 0
let videoUnmounted = false
const VIDEO_POLL_INTERVAL = 2000
const VIDEO_MAX_POLLS = 30

const comments = ref<Comment[]>([])
const commentTotal = ref(0)
const commentLoading = ref(false)
const commentQuery = reactive<{
  page: number
  size: number
  sort: SortType
  includeReplies: boolean
  q: string
}>({
  page: 1,
  size: 10,
  sort: 'time',
  includeReplies: false,
  q: ''
})

const statusMeta: Record<
  TaskStatus,
  { label: string; type: 'info' | 'primary' | 'warning' | 'success' | 'danger' }
> = {
  pending: { label: '等待中', type: 'info' },
  running: { label: '运行中', type: 'primary' },
  cooldown: { label: '冷却中', type: 'warning' },
  paused: { label: '已暂停', type: 'warning' },
  done: { label: '已完成', type: 'success' },
  failed: { label: '失败', type: 'danger' }
}

const shardStatusMeta: Record<ShardStatus, { label: string; type: 'info' | 'primary' | 'success' | 'danger' }> = {
  pending: { label: '等待中', type: 'info' },
  running: { label: '采集中', type: 'primary' },
  done: { label: '已完成', type: 'success' },
  failed: { label: '失败', type: 'danger' }
}

const targetTypeLabel: Record<string, string> = {
  video: '单个作品',
  user: '用户主页',
  keyword: '关键词'
}

const modeLabel: Record<string, string> = {
  full: '全量采集',
  incremental: '增量采集'
}

const isRunning = computed(() => detail.value?.status === 'running')

// 顶部区域左右布局：宽屏时右侧任务信息用 2 列，中等屏幕堆叠时恢复 3 列
const narrowScreen = ref(window.innerWidth <= 1480)
const descColumns = computed(() => (narrowScreen.value ? 3 : 2))

function handleResize() {
  narrowScreen.value = window.innerWidth <= 1480
}
const progressPercent = computed(() => {
  const task = detail.value
  if (!task) return 0
  // 第一阶段：一级评论分片；第二阶段：二级回复任务
  if (!task.total_shards || task.finished_shards < task.total_shards) {
    return task.total_shards ? Math.round((task.finished_shards / task.total_shards) * 100) : 0
  }
  if (task.reply_total > 0) {
    return Math.round((task.reply_done / task.reply_total) * 100)
  }
  return 100
})

const isReplyStage = computed(() => {
  const task = detail.value
  return (
    !!task &&
    task.status === 'running' &&
    task.total_shards > 0 &&
    task.finished_shards >= task.total_shards &&
    task.reply_total > 0 &&
    task.reply_done < task.reply_total
  )
})

let pollTimer: number | undefined

function syncTimer() {
  // 冷却中也要轮询，冷却结束自动恢复后界面能及时刷新
  const shouldPoll =
    detail.value?.status === 'running' || detail.value?.status === 'cooldown'
  if (shouldPoll && pollTimer === undefined) {
    pollTimer = window.setInterval(() => {
      loadDetail(true)
      loadComments(true)
    }, 3000)
  } else if (!shouldPoll && pollTimer !== undefined) {
    stopTimer()
  }
}

function stopTimer() {
  if (pollTimer !== undefined) {
    window.clearInterval(pollTimer)
    pollTimer = undefined
  }
}

async function loadDetail(silent = false) {
  if (!silent) loading.value = true
  try {
    detail.value = await fetchTaskDetail(taskId.value)
    syncTimer()
    loadVideoPreview()
  } catch {
    // 任务不存在或后端异常时停止轮询，错误提示已统一处理
    stopTimer()
  } finally {
    if (!silent) loading.value = false
  }
}

async function loadComments(silent = false) {
  if (!silent) commentLoading.value = true
  try {
    const data = await fetchComments({
      task_id: Number(taskId.value),
      only_top: commentQuery.includeReplies ? undefined : true,
      q: commentQuery.q.trim() || undefined,
      sort: commentQuery.sort,
      page: commentQuery.page,
      size: commentQuery.size
    })
    comments.value = data.items
    commentTotal.value = data.total
  } catch {
    // 错误提示由 axios 拦截器统一处理
  } finally {
    if (!silent) commentLoading.value = false
  }
}

function handleCommentSearch() {
  commentQuery.page = 1
  loadComments()
}

function handleCommentPageChange(page: number) {
  commentQuery.page = page
  loadComments()
}

function handleCommentSizeChange(size: number) {
  commentQuery.size = size
  commentQuery.page = 1
  loadComments()
}

function resolveAwemeId() {
  const shard = detail.value?.shards?.[0]
  if (shard?.aweme_id) return shard.aweme_id
  const value = detail.value?.target_value || ''
  const matched = value.match(/(?:video|note|share\/video)\/(\d{6,})/)
  if (matched) return matched[1]
  const raw = value.trim().match(/^(\d{6,})$/)
  return raw ? raw[1] : ''
}

async function loadVideoPreview(force = false) {
  if (videoPollTimer !== undefined) {
    window.clearTimeout(videoPollTimer)
    videoPollTimer = undefined
  }
  if (!force && videoLoaded.value) return
  const awemeId = resolveAwemeId()
  if (!awemeId) return
  previewAwemeId.value = awemeId
  videoLoaded.value = true
  videoLoading.value = true
  videoError.value = false
  videoPollCount = 0
  await pollVideoDetail(awemeId, force)
}

async function pollVideoDetail(awemeId: string, refresh: boolean) {
  try {
    const data = await fetchVideoDetail(awemeId, refresh)
    if (videoUnmounted) return
    if (data.pending) {
      // 后端正在后台打开视频页抓取详情，继续轮询
      videoPollCount += 1
      if (videoPollCount > VIDEO_MAX_POLLS) {
        videoError.value = true
        videoLoading.value = false
        return
      }
      videoPollTimer = window.setTimeout(
        () => pollVideoDetail(awemeId, false),
        VIDEO_POLL_INTERVAL
      )
      return
    }
    video.value = data
    videoLoading.value = false
  } catch {
    // 视频详情获取失败不影响任务本身：卡片继续展示任务里已有的视频信息
    if (videoUnmounted) return
    videoError.value = true
    videoLoading.value = false
  }
}

function retryVideoPreview() {
  coverFailed.value = false
  loadVideoPreview(true)
}

// 详情未返回时也能用抖音轻量播放页预览
const iframeSrc = computed(() => {
  if (video.value?.iframe_url) return video.value.iframe_url
  return previewAwemeId.value ? `https://www.douyin.com/light/${previewAwemeId.value}` : ''
})

const sourceLink = computed(() => {
  const value = detail.value?.target_value || ''
  return /^https?:\/\//.test(value) ? value : ''
})

function coverSrc() {
  return previewAwemeId.value ? videoCoverUrl(previewAwemeId.value) : ''
}

function openVideo() {
  if (previewAwemeId.value) {
    window.open(`https://www.douyin.com/video/${previewAwemeId.value}`, '_blank')
  }
}

function formatCount(value: number) {
  if (!value) return '0'
  return value >= 10000 ? `${(value / 10000).toFixed(1)}万` : String(value)
}

function shortId(value: string) {
  return value.length > 8 ? `…${value.slice(-8)}` : value
}

function imageCount(comment: Comment) {
  if (!comment.images) return 0
  try {
    const list = JSON.parse(comment.images)
    return Array.isArray(list) ? list.length : 0
  } catch {
    return 0
  }
}

function avatarText(comment: Comment) {
  return (comment.user_name || '匿').slice(0, 1)
}

async function handleAction(action: TaskAction) {
  const task = detail.value
  if (!task) return
  actionLoading.value = true
  try {
    // 动作接口只返回任务本体，分片列表保持不变
    const updated = await runTaskAction(task.id, action)
    Object.assign(task, updated)
    const tips: Record<TaskAction, string> = {
      start: '任务已启动',
      pause: '任务已暂停',
      resume: '任务已恢复'
    }
    ElMessage.success(tips[action])
    syncTimer()
  } catch {
    // 错误提示由 axios 拦截器统一处理
  } finally {
    actionLoading.value = false
  }
}

async function handleDeleteTask() {
  const task = detail.value
  if (!task) return
  if (task.status === 'running') {
    ElMessage.warning('任务正在运行中，请先暂停后再删除')
    return
  }
  try {
    await ElMessageBox.confirm(
      `确定删除任务「${task.name}」吗？该任务下的 ${task.comment_count} 条评论会一并删除；` +
        '如果评论同时被其他任务采集，则会保留，不会误删。',
      '删除任务',
      {
        type: 'warning',
        confirmButtonText: '删除',
        cancelButtonText: '取消',
        confirmButtonClass: 'el-button--danger'
      }
    )
  } catch {
    return
  }
  deleteLoading.value = true
  try {
    const result = await deleteTask(task.id)
    let message = `任务已删除，清理评论 ${result.deleted_comments} 条`
    if (result.kept_comments > 0) {
      message += `；另有 ${result.kept_comments} 条评论被其他任务引用，已保留`
    }
    ElMessage.success(message)
    stopTimer()
    router.push('/tasks')
  } catch {
    // 错误提示由 axios 拦截器统一处理
  } finally {
    deleteLoading.value = false
  }
}

function formatClock(value: string | null) {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  const pad = (num: number) => String(num).padStart(2, '0')
  return `${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`
}

function formatTime(value: string | null) {
  if (!value) return '-'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  const pad = (num: number) => String(num).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(
    date.getHours()
  )}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`
}

function shardProgress(shard: { page_no: number; status: string }) {
  const maxPages = detail.value?.max_pages ?? 1
  if (!maxPages || maxPages <= 0) {
    // 全量爬取没有固定页数：完成后 100%，运行中随页数缓慢增长
    return shard.status === 'done' ? 100 : Math.min(95, 5 + shard.page_no)
  }
  return Math.min(100, Math.round((shard.page_no / Math.max(1, maxPages)) * 100))
}

onMounted(() => {
  window.addEventListener('resize', handleResize)
  loadDetail()
  loadComments()
})

onBeforeUnmount(() => {
  videoUnmounted = true
  stopTimer()
  window.removeEventListener('resize', handleResize)
  if (videoPollTimer !== undefined) {
    window.clearTimeout(videoPollTimer)
    videoPollTimer = undefined
  }
})
</script>

<template>
  <div class="page" v-loading="loading">
    <div class="header">
      <div class="header-left">
        <button class="back-pill pressable" aria-label="返回任务列表" @click="router.push('/tasks')">
          <el-icon :size="16"><ArrowLeft /></el-icon>
        </button>
        <h2 class="task-title">{{ detail?.name || '任务详情' }}</h2>
        <el-tag v-if="detail" :type="statusMeta[detail.status].type" effect="light">
          <span v-if="detail.status === 'running'" class="pulse-dot"></span>
          {{ statusMeta[detail.status].label }}
        </el-tag>
        <span v-if="detail?.status === 'cooldown'" class="cooldown-tip">
          {{ detail.cooldown_kind === 'slide' ? '需完成滑块验证' : '命中风控' }}，{{
            detail.cooldown_until ? `${formatClock(detail.cooldown_until)} 后` : ''
          }}自动继续采集
        </span>
      </div>

      <div v-if="detail" class="header-right">
        <el-button @click="router.push({ path: '/comments', query: { task_id: detail.id } })">
          <el-icon class="btn-icon"><ChatLineSquare /></el-icon>
          查看评论
        </el-button>
        <el-button type="danger" plain :loading="deleteLoading" @click="handleDeleteTask">
          <el-icon class="btn-icon"><Delete /></el-icon>
          删除任务
        </el-button>
        <el-button
          v-if="detail.status === 'running' || detail.status === 'cooldown'"
          :loading="actionLoading"
          @click="handleAction('pause')"
        >
          <el-icon class="btn-icon"><VideoPause /></el-icon>
          暂停
        </el-button>
        <el-button
          v-else-if="detail.status === 'paused'"
          type="primary"
          :loading="actionLoading"
          @click="handleAction('resume')"
        >
          <el-icon class="btn-icon"><VideoPlay /></el-icon>
          恢复
        </el-button>
        <el-button
          v-else
          type="primary"
          :disabled="detail.status === 'done'"
          :loading="actionLoading"
          @click="handleAction('start')"
        >
          <el-icon class="btn-icon"><VideoPlay /></el-icon>
          启动
        </el-button>
      </div>
    </div>

    <el-alert
      v-if="detail?.error"
      :type="detail.status === 'cooldown' ? 'warning' : 'error'"
      :closable="false"
      show-icon
      :title="detail.error"
      class="error-alert"
    />

    <div v-if="detail" class="top-layout">
      <div v-if="previewAwemeId" class="top-preview">
        <div class="card video-preview-card">
          <div class="video-cover" @click="openVideo">
            <img
              v-if="video?.cover_url && !coverFailed"
              :src="coverSrc()"
              class="cover-img"
              alt="视频封面"
              @error="coverFailed = true"
            />
            <div v-else class="cover-placeholder">
              <el-icon :size="34"><VideoCamera /></el-icon>
              <span>{{ videoLoading ? '封面加载中...' : '点击打开抖音查看' }}</span>
              <span class="cover-id num">ID {{ previewAwemeId }}</span>
            </div>
            <div v-if="video?.cover_url && !coverFailed" class="play-mask">
              <el-icon :size="42"><VideoPlay /></el-icon>
            </div>
          </div>
          <div class="video-meta">
            <div class="preview-title" :title="video?.desc || ''">
              {{
                video?.desc ||
                (videoLoading ? '正在获取视频信息...' : `抖音作品 ${previewAwemeId}`)
              }}
            </div>
            <div class="video-author">
              <template v-if="video?.author_name">
                <el-avatar :size="24" :src="video.author_avatar || undefined" class="video-avatar">
                  {{ video.author_name.slice(0, 1) }}
                </el-avatar>
                <span class="author-name">{{ video.author_name }}</span>
                <span v-if="video.publish_time" class="video-sub num">
                  发布于 {{ formatTime(video.publish_time) }}
                </span>
              </template>
              <template v-else>
                <el-avatar :size="24" class="video-avatar">抖</el-avatar>
                <span class="author-name muted">
                  作者信息{{ videoLoading ? '加载中...' : '暂不可用' }}
                </span>
              </template>
            </div>
            <div class="video-stats">
              <span>点赞 <b class="num">{{ video ? formatCount(video.digg_count) : '-' }}</b></span>
              <span>
                评论
                <b class="num">{{ formatCount(detail.platform_total || video?.comment_count || 0) }}</b>
              </span>
              <span>收藏 <b class="num">{{ video ? formatCount(video.collect_count) : '-' }}</b></span>
              <span>分享 <b class="num">{{ video ? formatCount(video.share_count) : '-' }}</b></span>
            </div>
            <div class="video-extra">
              <span>作品 ID <b class="num">{{ previewAwemeId }}</b></span>
              <span>已采集评论 <b class="num">{{ detail.comment_count }}</b></span>
              <span>回复 <b class="num">{{ detail.reply_done }}/{{ detail.reply_total }}</b></span>
              <el-link
                v-if="sourceLink"
                :href="sourceLink"
                target="_blank"
                type="primary"
                :underline="false"
                class="source-link"
              >
                原始链接
              </el-link>
            </div>
            <div class="video-actions">
              <el-button size="small" type="primary" @click="openVideo">打开抖音查看</el-button>
              <el-button size="small" :disabled="!iframeSrc" @click="playVisible = true">
                在线预览
              </el-button>
              <el-button
                v-if="videoError"
                size="small"
                link
                type="primary"
                class="retry-btn"
                @click="retryVideoPreview"
              >
                <el-icon class="btn-icon"><Refresh /></el-icon>
                视频信息获取失败，重试
              </el-button>
            </div>
          </div>
        </div>
      </div>

      <div class="top-detail">
        <div class="card info-card">
          <div class="card-header">
            <span class="card-title">任务信息</span>
            <div class="overall-progress">
              <span v-if="isReplyStage" class="stage-tip">
                回复抓取中 {{ detail?.reply_done }}/{{ detail?.reply_total }}
              </span>
              <span class="card-sub">整体进度</span>
              <el-progress
                :percentage="progressPercent"
                :stroke-width="6"
                color="#FE2C55"
                class="overall-bar"
              />
            </div>
          </div>
          <el-descriptions :column="descColumns" border class="info-desc">
            <el-descriptions-item label="采集目标">
              <span class="mono-value num">{{ detail.target_value }}</span>
            </el-descriptions-item>
            <el-descriptions-item label="目标类型">
              {{ targetTypeLabel[detail.target_type] || detail.target_type }}
            </el-descriptions-item>
            <el-descriptions-item label="采集模式">
              {{ modeLabel[detail.mode] || detail.mode }}
            </el-descriptions-item>
            <el-descriptions-item label="采集范围">
              <span class="num">{{ detail.max_pages > 0 ? `最多 ${detail.max_pages} 页` : '全量爬取' }}</span>
            </el-descriptions-item>
            <el-descriptions-item label="评论数">
              <span class="num">{{ detail.comment_count }}</span>
            </el-descriptions-item>
            <el-descriptions-item label="平台评论数">
              <el-tooltip
                content="抖音平台显示的评论总数（含回复），可能包含平台折叠或接口不返回的评论"
                placement="top"
              >
                <span class="num">{{ detail.platform_total || '-' }}</span>
              </el-tooltip>
            </el-descriptions-item>
            <el-descriptions-item label="回复任务">
              <span class="num">{{ detail.reply_done }} / {{ detail.reply_total }}</span>
            </el-descriptions-item>
            <el-descriptions-item label="创建时间">
              <span class="num">{{ formatTime(detail.created_at) }}</span>
            </el-descriptions-item>
            <el-descriptions-item label="更新时间">
              <span class="num">{{ formatTime(detail.updated_at) }}</span>
            </el-descriptions-item>
          </el-descriptions>
        </div>

        <div class="card shard-card">
          <div class="card-header">
            <span class="card-title">分片进度</span>
            <span class="card-sub">
              已完成 {{ detail.finished_shards }} / {{ detail.total_shards }}
            </span>
          </div>
          <el-table :data="detail.shards" style="width: 100%">
            <el-table-column label="作品 ID" min-width="170">
              <template #default="{ row }">
                <span class="num">{{ row.aweme_id }}</span>
              </template>
            </el-table-column>
            <el-table-column label="已采页数" width="160">
              <template #default="{ row }">
                <div class="progress-cell">
                  <el-progress
                    :percentage="shardProgress(row)"
                    :stroke-width="6"
                    :show-text="false"
                    color="#FE2C55"
                  />
                  <span class="progress-text num">{{ row.page_no }}/{{ detail.max_pages > 0 ? detail.max_pages : '全量' }}</span>
                </div>
              </template>
            </el-table-column>
            <el-table-column label="已采条数" width="84" align="right">
              <template #default="{ row }">
                <span class="num">{{ row.fetched }}</span>
              </template>
            </el-table-column>
            <el-table-column label="游标" width="90" align="right">
              <template #default="{ row }">
                <span class="num">{{ row.cursor }}</span>
              </template>
            </el-table-column>
            <el-table-column label="分片状态" width="84">
              <template #default="{ row }">
                <el-tag :type="shardStatusMeta[row.status as ShardStatus].type" effect="light">
                  {{ shardStatusMeta[row.status as ShardStatus].label }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="错误" min-width="100">
              <template #default="{ row }">
                <span class="error-text">{{ row.error || '-' }}</span>
              </template>
            </el-table-column>
            <template #empty>
              <el-empty description="暂无分片记录" :image-size="72" />
            </template>
          </el-table>
        </div>
      </div>
    </div>

    <div v-if="detail" class="card comment-card">
      <div class="card-header">
        <span class="card-title">任务评论</span>
        <span class="card-sub">共 {{ commentTotal }} 条</span>
      </div>

      <div class="comment-toolbar">
        <el-radio-group v-model="commentQuery.sort" size="small" @change="handleCommentSearch">
          <el-radio-button value="time">最新</el-radio-button>
          <el-radio-button value="digg">最热</el-radio-button>
        </el-radio-group>
        <el-checkbox v-model="commentQuery.includeReplies" @change="handleCommentSearch">
          包含二级回复
        </el-checkbox>
        <el-input
          v-model="commentQuery.q"
          placeholder="搜索评论内容或用户名"
          clearable
          size="small"
          class="comment-search"
          @keyup.enter="handleCommentSearch"
        />
        <el-button size="small" type="primary" @click="handleCommentSearch">查询</el-button>
        <el-button size="small" :loading="commentLoading" @click="loadComments()">刷新</el-button>
      </div>

      <el-table v-loading="commentLoading" :data="comments" row-key="id" style="width: 100%">
        <el-table-column label="用户" width="200">
          <template #default="{ row }">
            <div class="user-cell">
              <el-avatar :size="24" :src="row.user_avatar || undefined" class="user-avatar">
                {{ avatarText(row) }}
              </el-avatar>
              <div class="user-info">
                <div class="user-line">
                  <span class="user-name">{{ row.user_name || '匿名用户' }}</span>
                  <el-tag v-if="row.is_author" size="small" effect="light" class="author-tag">
                    作者
                  </el-tag>
                  <el-tag v-if="row.is_hot" size="small" effect="light" type="warning">热评</el-tag>
                </div>
                <div v-if="row.user_unique_id" class="user-sub num">
                  抖音号 {{ row.user_unique_id }}
                </div>
              </div>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="评论内容" min-width="280">
          <template #default="{ row }">
            <div class="content-cell">
              <span class="content" :title="row.content">{{ row.content }}</span>
              <div
                v-if="row.parent_id || imageCount(row) || row.sticker || row.reply_to_user_name"
                class="content-extra"
              >
                <el-tag v-if="row.parent_id" size="small" effect="plain" type="info">
                  二级回复
                </el-tag>
                <el-tag v-if="imageCount(row)" size="small" effect="plain">
                  图片 {{ imageCount(row) }}
                </el-tag>
                <el-tag v-if="row.sticker" size="small" effect="plain">表情</el-tag>
                <span v-if="row.reply_to_user_name" class="reply-to">
                  回复 @{{ row.reply_to_user_name }}
                </span>
              </div>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="作品" min-width="150">
          <template #default="{ row }">
            <span class="video-title" :title="row.aweme_id">
              {{ row.video_desc || `作品 ${shortId(row.aweme_id)}` }}
            </span>
          </template>
        </el-table-column>
        <el-table-column label="点赞" width="76" align="right">
          <template #default="{ row }">
            <span class="num">{{ row.digg_count }}</span>
          </template>
        </el-table-column>
        <el-table-column label="回复" width="76" align="right">
          <template #default="{ row }">
            <span class="num">{{ row.reply_count }}</span>
          </template>
        </el-table-column>
        <el-table-column label="IP 属地" width="90">
          <template #default="{ row }">
            <span class="ip">{{ row.ip_label || '-' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="发布时间" width="150">
          <template #default="{ row }">
            <span class="time num">{{ formatTime(row.create_time || row.collected_at) }}</span>
          </template>
        </el-table-column>
        <template #empty>
          <el-empty description="该任务暂无评论数据" :image-size="72" />
        </template>
      </el-table>

      <div v-if="commentTotal > 0" class="comment-pagination">
        <el-pagination
          v-model:current-page="commentQuery.page"
          v-model:page-size="commentQuery.size"
          :total="commentTotal"
          :page-sizes="[10, 20, 50]"
          layout="total, sizes, prev, pager, next"
          background
          @current-change="handleCommentPageChange"
          @size-change="handleCommentSizeChange"
        />
      </div>
    </div>

    <el-dialog v-model="playVisible" title="视频预览" width="760px" destroy-on-close>
      <div class="player-wrap">
        <iframe
          v-if="iframeSrc"
          :src="iframeSrc"
          class="video-frame"
          allow="autoplay; fullscreen; encrypted-media"
          allowfullscreen
        ></iframe>
        <el-empty v-else description="暂无可预览的视频地址" :image-size="64" />
      </div>
      <template #footer>
        <el-button @click="playVisible = false">关闭</el-button>
        <el-button type="primary" @click="openVideo">在抖音中打开</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 10px 14px;
  background: var(--glass-bg);
  border: 1px solid var(--glass-border);
  border-radius: var(--radius-lg);
  box-shadow: var(--glass-shadow), var(--glass-inner);
  -webkit-backdrop-filter: blur(var(--glass-blur)) saturate(180%);
  backdrop-filter: blur(var(--glass-blur)) saturate(180%);
}

.header-left {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
}

.back-pill {
  display: flex;
  flex: 0 0 auto;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  padding: 0;
  color: var(--text-primary);
  background: rgba(255, 255, 255, 0.72);
  border: 1px solid rgba(255, 255, 255, 0.85);
  border-radius: 50%;
  box-shadow: 0 4px 14px rgba(31, 38, 135, 0.1);
  cursor: pointer;
  -webkit-backdrop-filter: blur(12px);
  backdrop-filter: blur(12px);
}

.btn-icon {
  margin-right: 4px;
}

.task-title {
  margin: 0;
  font-size: 18px;
  font-weight: 600;
  color: var(--text-primary);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.header-right {
  display: flex;
  align-items: center;
  gap: 12px;
}

.cooldown-tip {
  font-size: 12px;
  color: #d97706;
  white-space: nowrap;
}

.error-alert {
  border-radius: var(--radius-md);
}

/* 顶部区域：左侧视频预览，右侧任务信息 + 分片进度，左右两栏等高、底部对齐 */
.top-layout {
  display: flex;
  align-items: stretch;
  gap: 16px;
}

.top-preview {
  display: flex;
  flex: 0 0 41%;
  min-width: 0;
}

.top-detail {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 16px;
  min-width: 0;
}

.video-preview-card {
  display: flex;
  overflow: hidden;
  flex: 1;
  align-items: stretch;
  gap: 14px;
  padding: 16px;
  min-width: 0;
}

.info-card,
.shard-card {
  transition: box-shadow var(--dur-mid) var(--ease-ios);
}

/* 封面按手机竖屏比例 9:16 展示，高度跟随卡片高度，避免底部留白 */
.video-cover {
  position: relative;
  flex: 0 0 auto;
  align-self: center;
  height: 100%;
  max-height: 420px;
  aspect-ratio: 9 / 16;
  overflow: hidden;
  border-radius: 16px;
  background: rgba(255, 255, 255, 0.5);
  box-shadow: 0 8px 24px rgba(22, 24, 35, 0.12);
  cursor: pointer;
}

.cover-img {
  display: block;
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.cover-placeholder {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 6px;
  width: 100%;
  height: 100%;
  padding: 0 8px;
  font-size: 12px;
  color: var(--text-secondary);
  text-align: center;
  background: linear-gradient(135deg, rgba(254, 44, 85, 0.1), rgba(78, 132, 255, 0.08));
}

.cover-id {
  font-size: 11px;
  color: var(--text-secondary);
  opacity: 0.75;
}

.play-mask {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  color: #fff;
  background: rgba(22, 24, 35, 0.28);
  -webkit-backdrop-filter: blur(2px);
  backdrop-filter: blur(2px);
  opacity: 0;
  transition: opacity var(--dur-mid) var(--ease-ios);
}

.play-mask .el-icon {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 64px;
  height: 64px;
  background: rgba(255, 255, 255, 0.2);
  border: 1px solid rgba(255, 255, 255, 0.45);
  border-radius: 50%;
  transform: scale(0.85);
  transition: transform var(--dur-mid) var(--ease-spring);
}

.video-cover:hover .play-mask {
  opacity: 1;
}

.video-cover:hover .play-mask .el-icon {
  transform: scale(1);
}

.video-cover:active .play-mask .el-icon {
  transform: scale(0.92);
}

.video-meta {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 10px;
  min-width: 0;
}

.preview-title {
  display: -webkit-box;
  overflow: hidden;
  font-size: 14px;
  font-weight: 600;
  line-height: 1.5;
  color: var(--text-primary);
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 3;
}

.video-author {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 8px;
  min-width: 0;
}

.video-avatar {
  flex: 0 0 auto;
  background: var(--brand-soft);
  color: var(--brand);
  font-size: 12px;
  font-weight: 600;
}

.author-name {
  font-size: 13px;
  font-weight: 500;
  color: var(--text-primary);
}

.author-name.muted {
  font-weight: 400;
  color: var(--text-secondary);
}

.video-sub {
  font-size: 12px;
  color: var(--text-secondary);
}

.video-stats {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 18px;
  font-size: 12px;
  color: var(--text-secondary);
}

.video-stats b {
  margin-left: 2px;
  font-weight: 600;
  color: var(--text-primary);
}

.video-extra {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px 18px;
  font-size: 12px;
  color: var(--text-secondary);
}

.video-extra b {
  margin-left: 2px;
  font-weight: 500;
  color: var(--text-primary);
}

.source-link {
  font-size: 12px;
  vertical-align: baseline;
}

.retry-btn {
  margin-left: 4px;
  font-size: 12px;
}

.video-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.player-wrap {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 100%;
  aspect-ratio: 16 / 9;
  overflow: hidden;
  border-radius: 10px;
  background: #000;
}

.video-frame {
  width: 100%;
  height: 100%;
  border: 0;
}

/* 中等屏幕下两栏过窄，改为上下堆叠，预览卡片恢复左封面右文字的固定尺寸布局 */
@media (max-width: 1480px) {
  .top-layout {
    flex-direction: column;
  }

  .top-preview {
    flex: none;
    width: 100%;
  }

  .video-cover {
    align-self: flex-start;
    width: 160px;
    height: auto;
  }

  .shard-card {
    flex: none;
  }
}

@media (max-width: 640px) {
  .header {
    flex-direction: column;
    align-items: stretch;
  }

  .header-right {
    flex-wrap: wrap;
    gap: 8px;
  }

  .video-preview-card {
    flex-direction: column;
  }

  .video-cover {
    align-self: center;
  }
}

.info-card,
.shard-card {
  padding-bottom: 20px;
}

/* 左侧内容更高时让分片卡片撑满右栏，保持两栏底部对齐 */
.shard-card {
  flex: 1;
}

.overall-progress {
  display: flex;
  align-items: center;
  gap: 12px;
}

.stage-tip {
  font-size: 12px;
  color: var(--brand);
}

.overall-bar {
  width: 220px;
}

.info-desc {
  margin: 16px 20px 0;
}

.mono-value {
  font-size: 12px;
  word-break: break-all;
}

.progress-cell {
  display: flex;
  align-items: center;
  gap: 8px;
}

.progress-cell :deep(.el-progress) {
  flex: 1;
  min-width: 0;
}

.progress-text {
  font-size: 12px;
  color: var(--text-secondary);
  white-space: nowrap;
}

.error-text {
  font-size: 12px;
  color: #d92d20;
}

.pulse-dot {
  display: inline-block;
  width: 6px;
  height: 6px;
  margin-right: 4px;
  border-radius: 50%;
  background: currentColor;
  animation: pulse 1.2s ease-in-out infinite;
}

.comment-card {
  padding-bottom: 16px;
}

.comment-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
  padding: 14px 20px 4px;
}

.comment-search {
  width: 220px;
}

.user-cell {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.user-avatar {
  flex: 0 0 auto;
  background: var(--brand-soft);
  color: var(--brand);
  font-size: 12px;
  font-weight: 600;
}

.user-info {
  min-width: 0;
}

.user-line {
  display: flex;
  align-items: center;
  gap: 4px;
  min-width: 0;
}

.author-tag {
  flex: 0 0 auto;
  border-color: transparent;
  background: var(--brand-soft);
  color: var(--brand);
}

.user-name {
  overflow: hidden;
  color: var(--text-primary);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.user-sub {
  margin-top: 2px;
  overflow: hidden;
  font-size: 12px;
  color: var(--text-secondary);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.content-cell {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}

.content {
  overflow: hidden;
  color: var(--text-primary);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.content-extra {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px;
}

.reply-to {
  font-size: 12px;
  color: var(--text-secondary);
}

.video-title {
  display: block;
  overflow: hidden;
  font-size: 13px;
  color: var(--text-primary);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.ip,
.time {
  font-size: 12px;
  color: var(--text-secondary);
}

.comment-pagination {
  display: flex;
  justify-content: flex-end;
  padding: 14px 12px 0;
}

@keyframes pulse {
  0%,
  100% {
    opacity: 1;
  }
  50% {
    opacity: 0.25;
  }
}
</style>
