<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { fetchCommentTaskSummary, fetchComments } from '../api/comments'
import { fetchTasks } from '../api/tasks'
import type { Comment, SortType, TaskCommentStat, TaskItem } from '../types'

const route = useRoute()
const router = useRouter()

const viewMode = ref<'tasks' | 'all'>('tasks')
const taskStats = ref<TaskCommentStat[]>([])
const taskStatsLoading = ref(false)

const comments = ref<Comment[]>([])
const total = ref(0)
const loading = ref(false)
const tasks = ref<TaskItem[]>([])

const filters = reactive<{
  task_id: number | undefined
  aweme_id: string
  q: string
  sort: SortType
  include_replies: boolean
}>({
  task_id: undefined,
  aweme_id: '',
  q: '',
  sort: 'time',
  include_replies: false
})

const pagination = reactive({ page: 1, size: 20 })

const statusMeta: Record<
  string,
  { label: string; type: 'info' | 'primary' | 'warning' | 'success' | 'danger' }
> = {
  pending: { label: '等待中', type: 'info' },
  running: { label: '运行中', type: 'primary' },
  paused: { label: '已暂停', type: 'warning' },
  done: { label: '已完成', type: 'success' },
  failed: { label: '失败', type: 'danger' }
}

const initialTaskId = Number(route.query.task_id)
if (!Number.isNaN(initialTaskId) && initialTaskId > 0) {
  filters.task_id = initialTaskId
  viewMode.value = 'all'
}

async function loadTaskStats() {
  taskStatsLoading.value = true
  try {
    taskStats.value = await fetchCommentTaskSummary()
  } catch {
    // 错误提示由 axios 拦截器统一处理
  } finally {
    taskStatsLoading.value = false
  }
}

function handleModeChange() {
  if (viewMode.value === 'all') {
    loadComments()
  } else {
    loadTaskStats()
  }
}

function goTaskDetail(taskId: number) {
  router.push(`/tasks/${taskId}`)
}

function formatDateTime(value: string | null) {
  if (!value) return '-'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  const pad = (num: number) => String(num).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(
    date.getHours()
  )}:${pad(date.getMinutes())}`
}

async function loadTasks() {
  try {
    const data = await fetchTasks({ page: 1, size: 100 })
    tasks.value = data.items
  } catch {
    // 错误提示由 axios 拦截器统一处理
  }
}

async function loadComments() {
  loading.value = true
  try {
    const data = await fetchComments({
      task_id: filters.task_id,
      aweme_id: filters.aweme_id.trim() || undefined,
      q: filters.q.trim() || undefined,
      only_top: filters.include_replies ? undefined : true,
      sort: filters.sort,
      page: pagination.page,
      size: pagination.size
    })
    comments.value = data.items
    total.value = data.total
  } catch {
    // 错误提示由 axios 拦截器统一处理
  } finally {
    loading.value = false
  }
}

function handleSearch() {
  pagination.page = 1
  loadComments()
}

function handleReset() {
  filters.task_id = undefined
  filters.aweme_id = ''
  filters.q = ''
  filters.sort = 'time'
  filters.include_replies = false
  pagination.page = 1
  pagination.size = 20
  if (route.query.task_id) {
    router.replace({ path: '/comments' })
  }
  loadComments()
}

function handlePageChange(page: number) {
  pagination.page = page
  loadComments()
}

function handleSizeChange(size: number) {
  pagination.size = size
  pagination.page = 1
  loadComments()
}

function goTask(taskId: number) {
  router.push(`/tasks/${taskId}`)
}

function shortId(value: string) {
  return value.length > 8 ? `…${value.slice(-8)}` : value
}

function formatTime(comment: Comment) {
  const value = comment.create_time || comment.collected_at
  if (!value) return '-'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  const pad = (num: number) => String(num).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(
    date.getHours()
  )}:${pad(date.getMinutes())}`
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

onMounted(() => {
  loadTasks()
  if (viewMode.value === 'all') {
    loadComments()
  } else {
    loadTaskStats()
  }
})
</script>

<template>
  <div class="page">
    <div class="card mode-bar">
      <el-radio-group v-model="viewMode" @change="handleModeChange">
        <el-radio-button value="tasks">按任务查看</el-radio-button>
        <el-radio-button value="all">全部评论</el-radio-button>
      </el-radio-group>
      <span class="mode-tip">按任务分组展示评论，点击任务卡片进入该任务的详情查看</span>
    </div>

    <template v-if="viewMode === 'tasks'">
      <div v-loading="taskStatsLoading" class="task-grid">
        <div
          v-for="(item, index) in taskStats"
          :key="item.task_id"
          class="card card-pressable task-card"
          :style="{ animationDelay: `${index * 45}ms` }"
          @click="goTaskDetail(item.task_id)"
        >
          <div class="task-card-head">
            <span class="task-name" :title="item.task_name">{{ item.task_name }}</span>
            <el-tag :type="statusMeta[item.status]?.type || 'info'" effect="light" size="small">
              {{ statusMeta[item.status]?.label || item.status }}
            </el-tag>
          </div>
          <div class="task-target" :title="item.target_value">
            {{ item.video_desc || item.target_value }}
          </div>
          <div class="task-stats">
            <div class="stat">
              <div class="stat-num num">{{ item.total }}</div>
              <div class="stat-label">评论总数</div>
            </div>
            <div class="stat">
              <div class="stat-num num">{{ item.top_count }}</div>
              <div class="stat-label">一级评论</div>
            </div>
            <div class="stat">
              <div class="stat-num num">{{ item.reply_count }}</div>
              <div class="stat-label">二级回复</div>
            </div>
          </div>
          <div class="task-card-foot">
            <span class="task-time num">{{ formatDateTime(item.updated_at) }}</span>
            <span class="task-link">查看详情 →</span>
          </div>
        </div>
      </div>
      <el-empty
        v-if="!taskStatsLoading && taskStats.length === 0"
        description="暂无任务评论数据，去任务中心启动一个采集任务吧"
        :image-size="72"
      />
    </template>

    <template v-else>
      <div class="card filter-card">
        <div class="filter-row">
          <div class="filter-item">
            <label class="filter-label">所属任务</label>
            <el-select
              v-model="filters.task_id"
              placeholder="全部任务"
              clearable
              filterable
              class="filter-input"
              @change="handleSearch"
            >
              <el-option
                v-for="task in tasks"
                :key="task.id"
                :label="`${task.name}（#${task.id}）`"
                :value="task.id"
              />
            </el-select>
          </div>
          <div class="filter-item">
            <label class="filter-label">作品 ID</label>
            <el-input
              v-model="filters.aweme_id"
              placeholder="输入作品 ID 精确筛选"
              clearable
              class="filter-input"
              @keyup.enter="handleSearch"
            />
          </div>
          <div class="filter-item">
            <label class="filter-label">关键词</label>
            <el-input
              v-model="filters.q"
              placeholder="搜索评论内容或用户名"
              clearable
              class="filter-input"
              @keyup.enter="handleSearch"
            />
          </div>
          <div class="filter-item">
            <label class="filter-label">排序</label>
            <el-radio-group v-model="filters.sort" @change="handleSearch">
              <el-radio-button value="time">最新</el-radio-button>
              <el-radio-button value="digg">最热</el-radio-button>
            </el-radio-group>
          </div>
          <div class="filter-item filter-check">
            <label class="filter-label">范围</label>
            <el-checkbox v-model="filters.include_replies" @change="handleSearch">
              包含二级回复
            </el-checkbox>
          </div>
          <div class="filter-actions">
            <el-button type="primary" @click="handleSearch">
              <el-icon class="btn-icon"><Search /></el-icon>
              查询
            </el-button>
            <el-button @click="handleReset">重置</el-button>
          </div>
        </div>
      </div>

      <div class="card table-card">
        <el-table v-loading="loading" :data="comments" row-key="id" style="width: 100%">
          <el-table-column label="所属任务" width="150">
            <template #default="{ row }">
              <div v-if="row.task_names.length" class="task-tags">
                <el-tag
                  v-for="(name, index) in row.task_names"
                  :key="name + index"
                  size="small"
                  effect="plain"
                  class="task-tag pressable"
                  @click="goTask(row.task_ids[index])"
                >
                  {{ name }}
                </el-tag>
              </div>
              <span v-else class="muted">-</span>
            </template>
          </el-table-column>
          <el-table-column label="所属作品" min-width="190">
            <template #default="{ row }">
              <div class="video-cell">
                <div class="video-title">{{ row.video_desc || `作品 ${shortId(row.aweme_id)}` }}</div>
                <div class="video-sub num" :title="row.aweme_id">
                  {{ row.video_author || row.aweme_id }}
                </div>
              </div>
            </template>
          </el-table-column>
          <el-table-column label="用户" width="210">
            <template #default="{ row }">
              <div class="user-cell">
                <el-avatar :size="28" :src="row.user_avatar || undefined" class="user-avatar">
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
          <el-table-column label="评论内容" min-width="300">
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
          <el-table-column label="点赞" width="80" align="right">
            <template #default="{ row }">
              <span class="num">{{ row.digg_count }}</span>
            </template>
          </el-table-column>
          <el-table-column label="回复" width="80" align="right">
            <template #default="{ row }">
              <span class="num">{{ row.reply_count }}</span>
            </template>
          </el-table-column>
          <el-table-column label="IP 属地" width="96">
            <template #default="{ row }">
              <span class="ip">{{ row.ip_label || '-' }}</span>
            </template>
          </el-table-column>
          <el-table-column label="发布时间" width="150">
            <template #default="{ row }">
              <span class="time num">{{ formatTime(row) }}</span>
            </template>
          </el-table-column>
          <template #empty>
            <el-empty description="暂无评论数据，可调整筛选条件后重试" :image-size="72" />
          </template>
        </el-table>

        <div class="pagination">
          <el-pagination
            v-model:current-page="pagination.page"
            v-model:page-size="pagination.size"
            :total="total"
            :page-sizes="[10, 20, 50]"
            layout="total, sizes, prev, pager, next"
            background
            @current-change="handlePageChange"
            @size-change="handleSizeChange"
          />
        </div>
      </div>
    </template>
  </div>
</template>

<style scoped>
.page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.mode-bar {
  display: flex;
  align-items: center;
  gap: 14px;
  padding: 10px 14px;
  flex-wrap: wrap;
}

.mode-tip {
  font-size: 12px;
  color: var(--text-secondary);
}

.task-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(300px, 1fr));
  gap: 16px;
  min-height: 120px;
}

.task-card {
  display: flex;
  flex-direction: column;
  gap: 11px;
  padding: 17px 18px;
  animation: card-in 0.45s var(--ease-ios) backwards;
}

@keyframes card-in {
  from {
    opacity: 0;
    transform: translateY(12px) scale(0.98);
  }
  to {
    opacity: 1;
    transform: translateY(0) scale(1);
  }
}

.task-card:hover {
  border-color: rgba(254, 44, 85, 0.35);
}

.task-card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.task-name {
  overflow: hidden;
  font-size: 14.5px;
  font-weight: 600;
  color: var(--text-primary);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.task-target {
  overflow: hidden;
  font-size: 12px;
  color: var(--text-secondary);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.task-stats {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px;
  padding: 11px 0;
  border-top: 1px solid rgba(22, 24, 35, 0.06);
  border-bottom: 1px solid rgba(22, 24, 35, 0.06);
}

.stat {
  text-align: center;
}

.stat-num {
  font-size: 19px;
  font-weight: 700;
  letter-spacing: -0.02em;
  color: var(--text-primary);
}

.stat-label {
  margin-top: 2px;
  font-size: 11.5px;
  color: var(--text-secondary);
}

.task-card-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 12px;
}

.task-time {
  color: var(--text-secondary);
}

.task-link {
  color: var(--brand);
  font-weight: 600;
  transition: transform var(--dur-fast) var(--ease-spring);
}

.task-card:hover .task-link {
  transform: translateX(2px);
}

.filter-card {
  padding: 14px 16px;
}

.filter-row {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-end;
  gap: 12px 14px;
}

.filter-item {
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.filter-label {
  font-size: 11.5px;
  font-weight: 500;
  color: var(--text-tertiary);
  padding-left: 2px;
}

.filter-input {
  width: 190px;
}

.filter-actions {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-left: auto;
}

.btn-icon {
  margin-right: 4px;
}

.table-card {
  padding: 6px 10px 0;
  overflow: hidden;
}

.muted {
  color: var(--text-secondary);
}

.task-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}

.task-tag {
  cursor: pointer;
}

.video-cell {
  min-width: 0;
}

.video-title {
  overflow: hidden;
  font-size: 13px;
  color: var(--text-primary);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.video-sub {
  margin-top: 2px;
  overflow: hidden;
  font-size: 12px;
  color: var(--text-secondary);
  text-overflow: ellipsis;
  white-space: nowrap;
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

.ip,
.time {
  font-size: 12px;
  color: var(--text-secondary);
}

.pagination {
  display: flex;
  justify-content: flex-end;
  padding: 14px 8px;
}
</style>
