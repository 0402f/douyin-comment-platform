<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { fetchHealth } from '../api/stats'

const route = useRoute()
const mockMode = ref(false)
const mobileNavOpen = ref(false)

const pageTitle = computed(() => (route.meta.title as string) || '工作台')

const activeMenu = computed(() => {
  if (route.path.startsWith('/tasks')) return '/tasks'
  if (route.path.startsWith('/comments')) return '/comments'
  if (route.path.startsWith('/accounts')) return '/accounts'
  return '/dashboard'
})

const menus = [
  { path: '/dashboard', label: '工作台', icon: 'DataBoard' },
  { path: '/tasks', label: '任务中心', icon: 'List' },
  { path: '/comments', label: '评论库', icon: 'ChatLineSquare' },
  { path: '/accounts', label: '账号池', icon: 'User' }
]

onMounted(async () => {
  try {
    const health = await fetchHealth()
    mockMode.value = health?.mock === true
  } catch {
    mockMode.value = false
  }
})
</script>

<template>
  <div class="layout">
    <!-- 移动端遮罩 -->
    <transition name="mask">
      <div v-if="mobileNavOpen" class="nav-mask" @click="mobileNavOpen = false"></div>
    </transition>

    <aside class="sidebar" :class="{ open: mobileNavOpen }">
      <div class="logo">
        <span class="logo-mark">
          <el-icon :size="16"><ChatDotRound /></el-icon>
        </span>
        <div class="logo-text">
          <span class="logo-title">评论采集平台</span>
          <span class="logo-sub">Douyin Collector</span>
        </div>
      </div>

      <nav class="side-nav">
        <router-link
          v-for="menu in menus"
          :key="menu.path"
          :to="menu.path"
          class="nav-item"
          :class="{ active: activeMenu === menu.path }"
          @click="mobileNavOpen = false"
        >
          <el-icon :size="18"><component :is="menu.icon" /></el-icon>
          <span>{{ menu.label }}</span>
          <span v-if="activeMenu === menu.path" class="nav-dot"></span>
        </router-link>
      </nav>

      <div class="sidebar-footer">
        <span class="version">v1.0.0</span>
      </div>
    </aside>

    <div class="main">
      <header class="topbar">
        <div class="topbar-left">
          <button class="menu-toggle pressable" aria-label="打开导航" @click="mobileNavOpen = true">
            <el-icon :size="20"><Fold /></el-icon>
          </button>
          <h1 class="topbar-title">{{ pageTitle }}</h1>
        </div>
        <div class="topbar-right">
          <el-tag v-if="mockMode" type="warning" effect="light" round size="small" class="mock-tag">
            <span class="demo-dot"></span>
            演示模式
          </el-tag>
          <div class="avatar-badge">
            <el-icon :size="15"><User /></el-icon>
          </div>
        </div>
      </header>

      <section class="content">
        <router-view v-slot="{ Component }">
          <transition name="page-fade" mode="out-in">
            <component :is="Component" />
          </transition>
        </router-view>
      </section>
    </div>
  </div>
</template>

<style scoped>
.layout {
  position: relative;
  z-index: 1;
  display: flex;
  min-height: 100vh;
}

/* ---------- 侧边栏：悬浮毛玻璃 ---------- */
.sidebar {
  position: sticky;
  top: 16px;
  display: flex;
  flex-direction: column;
  flex: 0 0 208px;
  align-self: flex-start;
  width: 208px;
  height: calc(100vh - 32px);
  margin: 16px 0 16px 16px;
  padding: 10px 10px 12px;
  background: rgba(255, 255, 255, 0.55);
  border: 1px solid rgba(255, 255, 255, 0.75);
  border-radius: 24px;
  box-shadow: 0 12px 40px rgba(31, 38, 135, 0.1), inset 0 1px 0 rgba(255, 255, 255, 0.9);
  -webkit-backdrop-filter: blur(26px) saturate(180%);
  backdrop-filter: blur(26px) saturate(180%);
  transition: transform 0.32s var(--ease-ios);
  z-index: 30;
}

.logo {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 10px 14px;
}

.logo-mark {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  color: #fff;
  background: linear-gradient(135deg, #fe2c55, #ff6b8b);
  border-radius: 11px;
  box-shadow: 0 6px 16px rgba(254, 44, 85, 0.35);
}

.logo-text {
  display: flex;
  flex-direction: column;
  line-height: 1.25;
}

.logo-title {
  font-size: 14px;
  font-weight: 700;
  letter-spacing: -0.01em;
  color: var(--text-primary);
}

.logo-sub {
  font-size: 10px;
  letter-spacing: 0.04em;
  color: var(--text-tertiary);
}

.side-nav {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 3px;
}

.nav-item {
  position: relative;
  display: flex;
  align-items: center;
  gap: 10px;
  height: 42px;
  padding: 0 12px;
  border-radius: 13px;
  font-size: 14px;
  font-weight: 500;
  color: #5b6170;
  transition: background var(--dur-fast) ease, color var(--dur-fast) ease,
    transform var(--dur-fast) var(--ease-spring);
  -webkit-tap-highlight-color: transparent;
}

.nav-item:hover {
  background: rgba(255, 255, 255, 0.65);
  color: var(--text-primary);
}

.nav-item:active {
  transform: scale(0.96);
}

.nav-item.active {
  color: var(--brand);
  background: rgba(255, 255, 255, 0.85);
  box-shadow: 0 4px 14px rgba(31, 38, 135, 0.08), inset 0 1px 0 rgba(255, 255, 255, 1);
}

.nav-item.active .el-icon {
  filter: drop-shadow(0 2px 6px rgba(254, 44, 85, 0.35));
}

.nav-dot {
  position: absolute;
  right: 12px;
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--brand);
  box-shadow: 0 0 8px var(--brand-glow);
}

.sidebar-footer {
  padding: 8px 12px 0;
}

.version {
  font-size: 11px;
  color: var(--text-tertiary);
  letter-spacing: 0.04em;
}

/* ---------- 主区域 ---------- */
.main {
  display: flex;
  flex: 1;
  flex-direction: column;
  min-width: 0;
}

.topbar {
  position: sticky;
  top: 0;
  z-index: 20;
  display: flex;
  align-items: center;
  justify-content: space-between;
  height: 60px;
  margin: 16px 16px 0;
  padding: 0 18px;
  background: rgba(255, 255, 255, 0.55);
  border: 1px solid rgba(255, 255, 255, 0.72);
  border-radius: 20px;
  box-shadow: 0 8px 28px rgba(31, 38, 135, 0.07), inset 0 1px 0 rgba(255, 255, 255, 0.9);
  -webkit-backdrop-filter: blur(24px) saturate(180%);
  backdrop-filter: blur(24px) saturate(180%);
}

.topbar-left {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.menu-toggle {
  display: none;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  padding: 0;
  color: var(--text-primary);
  background: rgba(255, 255, 255, 0.7);
  border: 1px solid rgba(22, 24, 35, 0.06);
  border-radius: 11px;
}

.topbar-title {
  margin: 0;
  font-size: 17px;
  font-weight: 700;
  letter-spacing: -0.02em;
  color: var(--text-primary);
}

.topbar-right {
  display: flex;
  align-items: center;
  gap: 10px;
}

.demo-dot {
  display: inline-block;
  width: 6px;
  height: 6px;
  margin-right: 5px;
  border-radius: 50%;
  background: #f79009;
  box-shadow: 0 0 8px rgba(247, 144, 9, 0.6);
  animation: demo-blink 1.6s ease-in-out infinite;
}

@keyframes demo-blink {
  0%,
  100% {
    opacity: 1;
  }
  50% {
    opacity: 0.35;
  }
}

.avatar-badge {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  color: #5b6170;
  background: rgba(255, 255, 255, 0.78);
  border: 1px solid rgba(255, 255, 255, 0.85);
  border-radius: 50%;
  box-shadow: 0 2px 10px rgba(31, 38, 135, 0.08);
}

.content {
  flex: 1;
  padding: 16px 16px 28px;
  min-width: 0;
}

/* ---------- 移动端 ---------- */
.nav-mask {
  position: fixed;
  inset: 0;
  z-index: 25;
  background: rgba(22, 24, 35, 0.3);
  -webkit-backdrop-filter: blur(4px);
  backdrop-filter: blur(4px);
}

.mask-enter-active,
.mask-leave-active {
  transition: opacity 0.24s ease;
}

.mask-enter-from,
.mask-leave-to {
  opacity: 0;
}

@media (max-width: 900px) {
  .menu-toggle {
    display: flex;
  }

  .sidebar {
    position: fixed;
    top: 12px;
    left: 12px;
    height: calc(100vh - 24px);
    margin: 0;
    transform: translateX(-115%);
  }

  .sidebar.open {
    transform: translateX(0);
  }

  .topbar {
    margin: 12px 12px 0;
  }

  .content {
    padding: 12px 12px 24px;
  }
}
</style>
