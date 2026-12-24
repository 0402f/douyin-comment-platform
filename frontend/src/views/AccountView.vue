<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  cancelQrLogin,
  deleteAccount,
  enableAccount,
  fetchAccounts,
  fetchQrLogin,
  startQrLogin
} from '../api/accounts'
import type { Account, LoginSession } from '../types'

const accounts = ref<Account[]>([])
const loading = ref(false)

const qrVisible = ref(false)
const session = ref<LoginSession | null>(null)
let pollTimer: number | undefined

async function loadAccounts() {
  loading.value = true
  try {
    accounts.value = await fetchAccounts()
  } catch {
    // 错误提示由 axios 拦截器统一处理
  } finally {
    loading.value = false
  }
}

function stopPolling() {
  if (pollTimer !== undefined) {
    window.clearInterval(pollTimer)
    pollTimer = undefined
  }
}

let pollFailures = 0

function startPolling() {
  stopPolling()
  pollFailures = 0
  pollTimer = window.setInterval(async () => {
    if (!session.value) return
    try {
      const data = await fetchQrLogin(session.value.session_id)
      pollFailures = 0
      session.value = data
      if (data.status === 'success') {
        stopPolling()
        ElMessage.success('登录成功，账号已加入账号池')
        await loadAccounts()
        window.setTimeout(() => {
          qrVisible.value = false
        }, 1200)
      } else if (data.status !== 'pending') {
        stopPolling()
      }
    } catch {
      // 网络抖动不立即停止，连续失败 3 次再停
      pollFailures += 1
      if (pollFailures >= 3) {
        stopPolling()
      }
    }
  }, 1500)
}

async function openQrDialog() {
  qrVisible.value = true
  session.value = null
  try {
    session.value = await startQrLogin()
    startPolling()
  } catch {
    qrVisible.value = false
  }
}

async function retryQrLogin() {
  if (session.value) {
    try {
      await cancelQrLogin(session.value.session_id)
    } catch {
      // 会话可能已过期，忽略
    }
  }
  stopPolling()
  await openQrDialog()
}

async function handleQrClosed() {
  stopPolling()
  if (session.value && session.value.status === 'pending') {
    try {
      await cancelQrLogin(session.value.session_id)
    } catch {
      // 会话可能已过期，忽略
    }
  }
  session.value = null
}

async function handleEnable(row: Account) {
  try {
    await enableAccount(row.id)
    ElMessage.success('账号已启用')
    await loadAccounts()
  } catch {
    // 错误提示由 axios 拦截器统一处理
  }
}

async function handleDelete(row: Account) {
  try {
    await ElMessageBox.confirm(`确定删除账号「${row.nickname}」吗？`, '删除账号', {
      type: 'warning',
      confirmButtonText: '删除',
      cancelButtonText: '取消'
    })
  } catch {
    return
  }
  try {
    await deleteAccount(row.id)
    ElMessage.success('已删除')
    await loadAccounts()
  } catch {
    // 错误提示由 axios 拦截器统一处理
  }
}

function formatTime(value: string | null) {
  if (!value) return '-'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  const pad = (num: number) => String(num).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(
    date.getHours()
  )}:${pad(date.getMinutes())}`
}

onMounted(loadAccounts)
onBeforeUnmount(stopPolling)
</script>

<template>
  <div class="page">
    <div class="card intro">
      <div>
        <div class="intro-title">账号池</div>
        <div class="intro-desc">
          可多次扫码登录，添加多个账号。采集任务会按最久未用轮换可用账号：多个账号时自动并发提速，
          只有一个账号时单账号串行；并配合随机等待、真人停顿、随机滚动等方式降低风控概率。
          被风控冻结的账号可在这里手动启用。
        </div>
      </div>
      <el-button type="primary" @click="openQrDialog">
        <el-icon><Plus /></el-icon>
        <span>扫码登录</span>
      </el-button>
    </div>

    <div class="card table-card">
      <el-table
        v-loading="loading"
        :data="accounts"
        empty-text="暂无账号，点击右上角「扫码登录」添加"
      >
        <el-table-column prop="nickname" label="账号" min-width="170" />
        <el-table-column label="状态" width="100">
          <template #default="{ row }">
            <el-tag :type="row.status === 'active' ? 'success' : 'danger'" effect="light">
              {{ row.status === 'active' ? '可用' : '已冻结' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="风险等级" width="100">
          <template #default="{ row }">
            <span class="num">{{ row.risk_level }}</span>
          </template>
        </el-table-column>
        <el-table-column label="Cookie" width="100">
          <template #default="{ row }">{{ row.has_cookie ? '已保存' : '无' }}</template>
        </el-table-column>
        <el-table-column label="登录态" width="100">
          <template #default="{ row }">{{ row.has_storage_state ? '已保存' : '无' }}</template>
        </el-table-column>
        <el-table-column label="最近使用" width="160">
          <template #default="{ row }">{{ formatTime(row.last_used_at) }}</template>
        </el-table-column>
        <el-table-column label="添加时间" width="160">
          <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="130" fixed="right">
          <template #default="{ row }">
            <el-button
              v-if="row.status !== 'active'"
              type="success"
              link
              @click="handleEnable(row)"
            >
              启用
            </el-button>
            <el-button type="danger" link @click="handleDelete(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <el-dialog
      v-model="qrVisible"
      title="扫码登录抖音"
      width="380px"
      :close-on-click-modal="false"
      :close-on-press-escape="false"
      @closed="handleQrClosed"
    >
      <div class="qr-body">
        <template v-if="!session || (session.status === 'pending' && !session.qr_image)">
          <div class="qr-placeholder">
            <el-icon class="is-loading" :size="28"><Loading /></el-icon>
            <div>正在打开抖音登录页，约需 10~20 秒...</div>
          </div>
        </template>
        <template v-else-if="session.status === 'pending'">
          <img :src="session.qr_image || ''" class="qr-image" alt="抖音登录二维码" />
          <div class="qr-tip">{{ session.message }}</div>
          <div class="qr-sub">打开抖音 App，点击左上角「扫一扫」</div>
        </template>
        <template v-else-if="session.status === 'success'">
          <el-result icon="success" title="登录成功" sub-title="账号已加入账号池" />
        </template>
        <template v-else>
          <el-result icon="warning" title="登录未完成" :sub-title="session.message">
            <template #extra>
              <el-button type="primary" @click="retryQrLogin">重新获取二维码</el-button>
            </template>
          </el-result>
        </template>
      </div>
    </el-dialog>
  </div>
</template>

<style scoped>
.page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.intro {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 24px;
  padding: 18px 20px;
}

.intro-title {
  margin-bottom: 6px;
  font-size: 15px;
  font-weight: 600;
  color: var(--text-primary);
}

.intro-desc {
  max-width: 680px;
  font-size: 13px;
  line-height: 1.6;
  color: var(--text-secondary);
}

.table-card {
  padding: 8px 12px 12px;
}

.qr-body {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 12px;
  min-height: 240px;
}

.qr-image {
  width: 200px;
  height: 200px;
  border: 1px solid var(--border-color);
  border-radius: 8px;
}

.qr-tip {
  font-size: 14px;
  font-weight: 500;
  color: var(--text-primary);
}

.qr-sub {
  font-size: 12px;
  color: var(--text-secondary);
}

.qr-placeholder {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
  font-size: 13px;
  color: var(--text-secondary);
}
</style>
