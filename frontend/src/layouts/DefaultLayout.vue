<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { fetchHealth } from '../api/stats'

const route = useRoute()
const mockMode = ref(false)

const pageTitle = computed(() => (route.meta.title as string) || '工作台')

const activeMenu = computed(() => {
  if (route.path.startsWith('/tasks')) return '/tasks'
  if (route.path.startsWith('/comments')) return '/comments'
  if (route.path.startsWith('/accounts')) return '/accounts'
  return '/dashboard'
})

onMounted(async () => {
  try {
    const health = await fetchHealth()
    mockMode.value = health?.mock === true
  } catch {
    // 健康检查失败不影响主流程，忽略提示
    mockMode.value = false
  }
})
</script>

<template>
  <div class="layout">
    <aside class="sidebar">
      <div class="logo">
        <span class="logo-mark"></span>
        <span class="logo-text">评论采集平台</span>
      </div>

      <el-menu
        class="side-menu"
        :default-active="activeMenu"
        router
        background-color="#161823"
        text-color="#b7bbc7"
        active-text-color="#ffffff"
      >
        <el-menu-item index="/dashboard">
          <el-icon><DataBoard /></el-icon>
          <span>工作台</span>
        </el-menu-item>
        <el-menu-item index="/tasks">
          <el-icon><List /></el-icon>
          <span>任务中心</span>
        </el-menu-item>
        <el-menu-item index="/comments">
          <el-icon><ChatLineSquare /></el-icon>
          <span>评论库</span>
        </el-menu-item>
        <el-menu-item index="/accounts">
          <el-icon><User /></el-icon>
          <span>账号池</span>
        </el-menu-item>
      </el-menu>

      <div class="sidebar-footer">v1.0.0</div>
    </aside>

    <div class="main">
      <header class="topbar">
        <h1 class="topbar-title">{{ pageTitle }}</h1>
        <div class="topbar-right">
          <el-tag v-if="mockMode" type="warning" effect="light" round size="small" class="mock-tag">
            演示模式
          </el-tag>
        </div>
      </header>

      <section class="content">
        <router-view />
      </section>
    </div>
  </div>
</template>

<style scoped>
.layout {
  display: flex;
  min-height: 100vh;
  background: var(--page-bg);
}

.sidebar {
  position: sticky;
  top: 0;
  display: flex;
  flex-direction: column;
  flex: 0 0 220px;
  width: 220px;
  height: 100vh;
  background: #161823;
}

.logo {
  display: flex;
  align-items: center;
  gap: 10px;
  height: 64px;
  padding: 0 20px;
}

.logo-mark {
  width: 10px;
  height: 10px;
  border-radius: 3px;
  background: var(--brand);
}

.logo-text {
  font-size: 15px;
  font-weight: 600;
  color: #fff;
  letter-spacing: 0.5px;
}

.side-menu {
  flex: 1;
  border-right: none;
  padding-top: 8px;
}

.side-menu :deep(.el-menu-item) {
  height: 44px;
  line-height: 44px;
  margin: 4px 10px;
  border-radius: 8px;
  font-size: 14px;
}

.side-menu :deep(.el-menu-item:hover) {
  background-color: rgba(255, 255, 255, 0.06) !important;
  color: #fff;
}

.side-menu :deep(.el-menu-item.is-active) {
  background-color: var(--brand) !important;
  color: #fff !important;
  font-weight: 500;
}

.sidebar-footer {
  padding: 16px 20px;
  font-size: 12px;
  color: #5b606e;
}

.main {
  display: flex;
  flex: 1;
  flex-direction: column;
  min-width: 0;
}

.topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  height: 64px;
  padding: 0 28px;
  background: #fff;
  border-bottom: 1px solid var(--border-color);
}

.topbar-title {
  margin: 0;
  font-size: 17px;
  font-weight: 600;
  color: var(--text-primary);
}

.topbar-right {
  display: flex;
  align-items: center;
  gap: 12px;
}

.mock-tag {
  border-color: #f7d9a8;
  background: #fff8ec;
  color: #b76e00;
}

.content {
  flex: 1;
  padding: 24px 28px 32px;
  background: var(--page-bg);
}
</style>
