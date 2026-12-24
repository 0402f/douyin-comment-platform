<script setup lang="ts">
import { onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox, type FormInstance, type FormRules } from 'element-plus'
import { useRouter } from 'vue-router'
import { createTask, deleteTask, fetchTasks, runTaskAction } from '../api/tasks'
import type { TaskAction, TaskItem, TaskStatus, TargetType } from '../types'

const router = useRouter()

const statusMeta: Record<
  TaskStatus,
  { label: string; type: 'info' | 'primary' | 'warning' | 'success' | 'danger' }
> = {
  pending: { label: '等待中', type: 'info' },
  running: { label: '运行中', type: 'primary' },
  cooldown: { label: '冷却中', type: 'warning' },
  paused: { label: '已暂停', type: 'warning' },
  done: { label: '已完成', type: 'success' },
  failed: { label: '失败', type: 'danger' },
  verifying: { label: '等待验证', type: 'warning' }
}

const statusOptions: { label: string; value: TaskStatus | '' }[] = [
  { label: '全部状态', value: '' },
  { label: '等待中', value: 'pending' },
  { label: '运行中', value: 'running' },
  { label: '冷却中', value: 'cooldown' },
  { label: '已暂停', value: 'paused' },
  { label: '已完成', value: 'done' },
  { label: '失败', value: 'failed' },
  { label: '等待验证', value: 'verifying' }
]

const tasks = ref<TaskItem[]>([])
const total = ref(0)
const loading = ref(false)
const actionLoadingId = ref<number | null>(null)
const deleteLoadingId = ref<number | null>(null)

const query = reactive<{ status: TaskStatus | ''; page: number; size: number }>({
  status: '',
  page: 1,
  size: 20
})

let refreshTimer: number | undefined

async function loadTasks(silent = false) {
  if (!silent) loading.value = true
  try {
    const data = await fetchTasks({
      status: query.status || undefined,
      page: query.page,
      size: query.size
    })
    tasks.value = data.items
    total.value = data.total
    syncTimer()
  } catch {
    // 错误提示由 axios 拦截器统一处理
  } finally {
    if (!silent) loading.value = false
  }
}

// 存在运行中或冷却中的任务时，每 5 秒静默刷新一次列表
function syncTimer() {
  const hasRunning = tasks.value.some(
    (task) => task.status === 'running' || task.status === 'cooldown'
  )
  if (hasRunning && refreshTimer === undefined) {
    refreshTimer = window.setInterval(() => loadTasks(true), 5000)
  } else if (!hasRunning && refreshTimer !== undefined) {
    window.clearInterval(refreshTimer)
    refreshTimer = undefined
  }
}

function handleFilter() {
  query.page = 1
  loadTasks()
}

function selectStatus(status: TaskStatus | '') {
  if (query.status === status) return
  query.status = status
  handleFilter()
}

function handlePageChange(page: number) {
  query.page = page
  loadTasks()
}

function handleSizeChange(size: number) {
  query.size = size
  query.page = 1
  loadTasks()
}

function progressOf(task: TaskItem) {
  if (task.total_shards && task.finished_shards < task.total_shards) {
    return Math.round((task.finished_shards / task.total_shards) * 100)
  }
  if (task.reply_total > 0) {
    return Math.round((task.reply_done / task.reply_total) * 100)
  }
  return task.total_shards ? 100 : 0
}

function formatTime(value: string) {
  if (!value) return '-'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  const pad = (num: number) => String(num).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(
    date.getHours()
  )}:${pad(date.getMinutes())}`
}

async function handleAction(task: TaskItem, action: TaskAction) {
  actionLoadingId.value = task.id
  try {
    await runTaskAction(task.id, action)
    const tips: Record<TaskAction, string> = {
      start: '任务已启动',
      pause: '任务已暂停',
      resume: '任务已恢复'
    }
    ElMessage.success(tips[action])
    await loadTasks(true)
  } catch {
    // 错误提示由 axios 拦截器统一处理
  } finally {
    actionLoadingId.value = null
  }
}

async function handleDelete(task: TaskItem) {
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
  deleteLoadingId.value = task.id
  try {
    const result = await deleteTask(task.id)
    let message = `任务已删除，清理评论 ${result.deleted_comments} 条`
    if (result.kept_comments > 0) {
      message += `；另有 ${result.kept_comments} 条评论被其他任务引用，已保留`
    }
    ElMessage.success(message)
    // 当前页删空后回退一页
    if (tasks.value.length === 1 && query.page > 1) {
      query.page -= 1
    }
    await loadTasks(true)
  } catch {
    // 错误提示由 axios 拦截器统一处理
  } finally {
    deleteLoadingId.value = null
  }
}

/* ---------- 新建任务弹窗 ---------- */
const dialogVisible = ref(false)
const submitting = ref(false)
const formRef = ref<FormInstance>()
const form = reactive<{
  name: string
  target_type: TargetType
  target_value: string
  max_pages: number
  full_crawl: boolean
  fetch_replies: boolean
}>({
  name: '',
  target_type: 'video',
  target_value: '',
  max_pages: 20,
  full_crawl: false,
  fetch_replies: true
})

const rules: FormRules = {
  name: [{ required: true, message: '请输入任务名称', trigger: 'blur' }],
  target_type: [{ required: true, message: '请选择目标类型', trigger: 'change' }],
  target_value: [{ required: true, message: '请输入作品链接或作品 ID', trigger: 'blur' }]
}

function openDialog() {
  form.name = ''
  form.target_type = 'video'
  form.target_value = ''
  form.max_pages = 20
  form.full_crawl = false
  form.fetch_replies = true
  dialogVisible.value = true
  formRef.value?.clearValidate()
}

async function submitForm() {
  if (!formRef.value) return
  const valid = await formRef.value.validate().catch(() => false)
  if (!valid) return

  submitting.value = true
  try {
    await createTask({
      name: form.name,
      target_type: form.target_type,
      target_value: form.target_value,
      mode: 'full',
      max_pages: form.full_crawl ? 0 : form.max_pages,
      fetch_replies: form.fetch_replies
    })
    ElMessage.success('任务创建成功')
    dialogVisible.value = false
    query.page = 1
    await loadTasks(true)
  } catch {
    // 错误提示由 axios 拦截器统一处理
  } finally {
    submitting.value = false
  }
}

onMounted(() => {
  loadTasks()
})

onBeforeUnmount(() => {
  if (refreshTimer !== undefined) {
    window.clearInterval(refreshTimer)
    refreshTimer = undefined
  }
})
</script>

<template>
  <div class="page">
    <div class="card toolbar">
      <div class="toolbar-left">
        <el-button type="primary" class="new-btn" @click="openDialog">
          <el-icon class="btn-icon"><Plus /></el-icon>
          新建任务
        </el-button>
        <div class="status-chips">
          <button
            v-for="option in statusOptions"
            :key="option.value"
            class="chip pressable"
            :class="{ active: query.status === option.value }"
            @click="selectStatus(option.value)"
          >
            {{ option.label }}
          </button>
        </div>
      </div>
      <span class="toolbar-count num">共 {{ total }} 个任务</span>
    </div>

    <div class="card table-card">
      <el-table v-loading="loading" :data="tasks" row-key="id" style="width: 100%">
        <el-table-column prop="name" label="任务名" min-width="180" show-overflow-tooltip>
          <template #default="{ row }">
            <span class="task-name pressable" @click="router.push(`/tasks/${row.id}`)">{{ row.name }}</span>
          </template>
        </el-table-column>
        <el-table-column label="目标" min-width="200" show-overflow-tooltip>
          <template #default="{ row }">
            <span class="target num">{{ row.target_value }}</span>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="110">
          <template #default="{ row }">
            <el-tooltip
              v-if="row.status === 'cooldown'"
              :content="
                row.error ||
                (row.cooldown_kind === 'slide'
                  ? '需完成滑块验证，冷却结束后自动重试'
                  : '命中风控，冷却结束后自动继续采集')
              "
              placement="top"
            >
              <el-tag :type="statusMeta[row.status as TaskStatus].type" effect="light">
                {{ statusMeta[row.status as TaskStatus].label }}
              </el-tag>
            </el-tooltip>
            <el-tag v-else :type="statusMeta[row.status as TaskStatus].type" effect="light">
              <span v-if="row.status === 'running'" class="pulse-dot"></span>
              {{ statusMeta[row.status as TaskStatus].label }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="进度" width="180">
          <template #default="{ row }">
            <div class="progress-cell">
              <el-progress
                :percentage="progressOf(row)"
                :stroke-width="6"
                :show-text="false"
                color="#FE2C55"
              />
              <span class="progress-text num">{{ row.finished_shards }}/{{ row.total_shards }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="评论数" width="100" align="right">
          <template #default="{ row }">
            <span class="num">{{ row.comment_count }}</span>
          </template>
        </el-table-column>
        <el-table-column label="创建时间" width="160">
          <template #default="{ row }">
            <span class="time num">{{ formatTime(row.created_at) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="200" fixed="right">
          <template #default="{ row }">
            <el-button
              v-if="row.status === 'running' || row.status === 'cooldown' || row.status === 'verifying'"
              link
              type="primary"
              :loading="actionLoadingId === row.id"
              @click="handleAction(row, 'pause')"
            >
              暂停
            </el-button>
            <el-button
              v-else-if="row.status === 'paused'"
              link
              type="primary"
              :loading="actionLoadingId === row.id"
              @click="handleAction(row, 'resume')"
            >
              恢复
            </el-button>
            <el-button
              v-else
              link
              type="primary"
              :disabled="row.status === 'done'"
              :loading="actionLoadingId === row.id"
              @click="handleAction(row, 'start')"
            >
              启动
            </el-button>
            <el-button link @click="router.push(`/tasks/${row.id}`)">详情</el-button>
            <el-button
              link
              type="danger"
              :loading="deleteLoadingId === row.id"
              @click="handleDelete(row)"
            >
              删除
            </el-button>
          </template>
        </el-table-column>
        <template #empty>
          <el-empty description="暂无任务，点击「新建任务」开始采集" :image-size="72" />
        </template>
      </el-table>

      <div class="pagination">
        <el-pagination
          v-model:current-page="query.page"
          v-model:page-size="query.size"
          :total="total"
          :page-sizes="[10, 20, 50]"
          layout="total, sizes, prev, pager, next"
          background
          @current-change="handlePageChange"
          @size-change="handleSizeChange"
        />
      </div>
    </div>

    <el-dialog v-model="dialogVisible" title="新建采集任务" width="520px" :close-on-click-modal="false">
      <el-form ref="formRef" :model="form" :rules="rules" label-width="96px">
        <el-form-item label="任务名称" prop="name">
          <el-input v-model="form.name" placeholder="例如：618 活动视频评论采集" maxlength="64" show-word-limit />
        </el-form-item>
        <el-form-item label="目标类型" prop="target_type">
          <el-select v-model="form.target_type" style="width: 100%">
            <el-option label="单个作品" value="video" />
            <el-option label="用户主页（即将支持）" value="user" disabled />
            <el-option label="关键词（即将支持）" value="keyword" disabled />
          </el-select>
        </el-form-item>
        <el-form-item label="作品链接或ID" prop="target_value">
          <el-input
            v-model="form.target_value"
            placeholder="粘贴抖音作品链接，或直接填写作品 ID"
            maxlength="512"
          />
        </el-form-item>
        <el-form-item label="采集内容">
          <div class="range-field">
            <el-checkbox v-model="form.fetch_replies">同时采集二级回复</el-checkbox>
            <span class="form-hint">关闭后只采一级评论，速度提升约 2~3 倍</span>
          </div>
        </el-form-item>
        <el-form-item label="采集范围">
          <div class="range-field">
            <el-checkbox v-model="form.full_crawl">全量爬取（不限页数，直到接口没有更多评论）</el-checkbox>
            <div v-if="!form.full_crawl" class="range-pages">
              <el-input-number v-model="form.max_pages" :min="1" :max="20000" controls-position="right" />
              <span class="form-hint">每页约 20 条评论，默认 20 页</span>
            </div>
          </div>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submitForm">创建任务</el-button>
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

.toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 12px 16px;
  flex-wrap: wrap;
}

.toolbar-left {
  display: flex;
  align-items: center;
  gap: 14px;
  flex-wrap: wrap;
  min-width: 0;
}

.btn-icon {
  margin-right: 4px;
}

.status-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  padding: 3px;
  background: rgba(22, 24, 35, 0.05);
  border-radius: 999px;
}

.chip {
  height: 30px;
  padding: 0 13px;
  font-size: 13px;
  font-weight: 500;
  color: var(--text-secondary);
  background: transparent;
  border: none;
  border-radius: 999px;
  cursor: pointer;
  transition: background var(--dur-fast) ease, color var(--dur-fast) ease,
    transform var(--dur-fast) var(--ease-spring), box-shadow var(--dur-fast) ease;
  -webkit-tap-highlight-color: transparent;
}

.chip:hover {
  color: var(--text-primary);
}

.chip.active {
  background: #fff;
  color: var(--brand);
  font-weight: 600;
  box-shadow: 0 2px 8px rgba(22, 24, 35, 0.12);
}

.toolbar-count {
  font-size: 12px;
  color: var(--text-secondary);
  white-space: nowrap;
}

.table-card {
  padding: 6px 10px 0;
  overflow: hidden;
}

.task-name {
  font-weight: 500;
  color: var(--text-primary);
}

.target {
  font-size: 12px;
  color: var(--text-secondary);
}

.time {
  font-size: 12px;
  color: var(--text-secondary);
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

.pagination {
  display: flex;
  justify-content: flex-end;
  padding: 14px 8px;
}

.form-hint {
  margin-left: 12px;
  font-size: 12px;
  color: var(--text-secondary);
}

.range-field {
  display: flex;
  flex-direction: column;
  gap: 8px;
  width: 100%;
}

.range-pages {
  display: flex;
  align-items: center;
}

.range-pages .form-hint {
  margin-left: 12px;
}

/* 运行中状态的呼吸圆点 */
.pulse-dot {
  display: inline-block;
  width: 6px;
  height: 6px;
  margin-right: 4px;
  border-radius: 50%;
  background: currentColor;
  animation: pulse 1.2s ease-in-out infinite;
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
