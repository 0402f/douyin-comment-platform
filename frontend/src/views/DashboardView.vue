<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import * as echarts from 'echarts'
import { useRouter } from 'vue-router'
import { fetchOverview } from '../api/stats'
import type { Overview } from '../types'

const router = useRouter()
const loading = ref(true)
const overview = ref<Overview | null>(null)
const chartRef = ref<HTMLDivElement | null>(null)
let chart: echarts.ECharts | null = null

const metrics = computed(() => [
  {
    label: '任务总数',
    value: overview.value?.task_total ?? 0,
    icon: 'Files',
    color: '#FE2C55',
    bg: 'linear-gradient(135deg, rgba(254, 44, 85, 0.16), rgba(254, 44, 85, 0.04))'
  },
  {
    label: '运行中任务',
    value: overview.value?.running_task ?? 0,
    icon: 'VideoPlay',
    color: '#3B82F6',
    bg: 'linear-gradient(135deg, rgba(59, 130, 246, 0.16), rgba(59, 130, 246, 0.04))'
  },
  {
    label: '评论总数',
    value: overview.value?.comment_total ?? 0,
    icon: 'ChatDotRound',
    color: '#12B76A',
    bg: 'linear-gradient(135deg, rgba(18, 183, 106, 0.16), rgba(18, 183, 106, 0.04))'
  },
  {
    label: '今日新增',
    value: overview.value?.today_comment ?? 0,
    icon: 'TrendCharts',
    color: '#F79009',
    bg: 'linear-gradient(135deg, rgba(247, 144, 9, 0.16), rgba(247, 144, 9, 0.04))'
  }
])

const trend = computed(() => overview.value?.trend ?? [])
const topVideos = computed(() => overview.value?.top_videos ?? [])
const recentComments = computed(() => overview.value?.recent_comments ?? [])

function shortId(awemeId: string) {
  return awemeId.length > 6 ? awemeId.slice(-6) : awemeId
}

function goTask(taskId: number) {
  router.push(`/tasks/${taskId}`)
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

function formatNumber(value: number) {
  return value.toLocaleString('zh-CN')
}

function renderChart() {
  if (!chartRef.value || trend.value.length === 0) return

  if (!chart) chart = echarts.init(chartRef.value)

  chart.setOption({
    grid: { left: 8, right: 18, top: 28, bottom: 6, containLabel: true },
    tooltip: {
      trigger: 'axis',
      backgroundColor: 'rgba(255, 255, 255, 0.88)',
      borderColor: 'rgba(255, 255, 255, 0.8)',
      borderWidth: 1,
      padding: [10, 14],
      textStyle: { color: '#161823', fontSize: 12 },
      extraCssText:
        'border-radius: 14px; box-shadow: 0 12px 32px rgba(31, 38, 135, 0.16); backdrop-filter: blur(16px);',
      axisPointer: { type: 'line', lineStyle: { color: 'rgba(254, 44, 85, 0.25)', width: 1 } }
    },
    xAxis: {
      type: 'category',
      boundaryGap: false,
      data: trend.value.map((item) => item.date),
      axisLine: { lineStyle: { color: 'rgba(22, 24, 35, 0.08)' } },
      axisTick: { show: false },
      axisLabel: { color: '#8a90a0', fontSize: 12 }
    },
    yAxis: {
      type: 'value',
      splitLine: { lineStyle: { color: 'rgba(22, 24, 35, 0.05)', type: 'dashed' } },
      axisLabel: { color: '#8a90a0', fontSize: 12 }
    },
    series: [
      {
        name: '采集评论数',
        type: 'line',
        smooth: 0.45,
        showSymbol: false,
        symbol: 'circle',
        symbolSize: 8,
        data: trend.value.map((item) => item.count),
        lineStyle: {
          width: 3,
          color: '#FE2C55',
          shadowColor: 'rgba(254, 44, 85, 0.35)',
          shadowBlur: 12,
          shadowOffsetY: 6
        },
        itemStyle: { color: '#FE2C55', borderColor: '#fff', borderWidth: 2 },
        emphasis: { itemStyle: { borderWidth: 3, shadowBlur: 10 } },
        areaStyle: {
          color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
            { offset: 0, color: 'rgba(254, 44, 85, 0.22)' },
            { offset: 1, color: 'rgba(254, 44, 85, 0)' }
          ])
        }
      }
    ]
  })
}

function handleResize() {
  chart?.resize()
}

onMounted(async () => {
  try {
    overview.value = await fetchOverview()
  } catch {
    // 错误提示已统一处理
  } finally {
    loading.value = false
    await nextTick()
    renderChart()
  }
  window.addEventListener('resize', handleResize)
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', handleResize)
  chart?.dispose()
  chart = null
})
</script>

<template>
  <div class="page" v-loading="loading">
    <div class="metrics">
      <div v-for="(item, index) in metrics" :key="item.label" class="card metric-card" :style="{ animationDelay: `${index * 60}ms` }">
        <div class="metric-icon" :style="{ background: item.bg, color: item.color }">
          <el-icon :size="21"><component :is="item.icon" /></el-icon>
        </div>
        <div class="metric-body">
          <div class="metric-label">{{ item.label }}</div>
          <div class="metric-value num">{{ formatNumber(item.value) }}</div>
        </div>
      </div>
    </div>

    <div class="panels">
      <div class="card chart-card">
        <div class="card-header">
          <span class="card-title">近 7 天采集趋势</span>
          <span class="card-sub">单位：条</span>
        </div>
        <div v-show="trend.length > 0" ref="chartRef" class="chart"></div>
        <el-empty v-if="!loading && trend.length === 0" description="暂无趋势数据" :image-size="72" />
      </div>

      <div class="card top-card">
        <div class="card-header">
          <span class="card-title">评论最多的作品</span>
          <span class="card-sub">Top 5</span>
        </div>
        <ul v-if="topVideos.length > 0" class="top-list">
          <li v-for="(video, index) in topVideos" :key="video.aweme_id" class="top-item">
            <span class="rank" :class="{ 'rank-top': index < 3 }">{{ index + 1 }}</span>
            <div class="top-info">
              <div class="aweme">{{ video.desc || `作品 ${shortId(video.aweme_id)}` }}</div>
              <div class="aweme-sub num" :title="video.aweme_id">
                {{ video.author_name || video.aweme_id }}
              </div>
            </div>
            <span class="count num">{{ formatNumber(video.comment_count) }}</span>
          </li>
        </ul>
        <el-empty v-else description="暂无作品数据" :image-size="72" />
      </div>
    </div>

    <div class="card recent-card">
      <div class="card-header">
        <span class="card-title">最新评论</span>
        <el-button link type="primary" @click="router.push('/comments')">查看全部</el-button>
      </div>
      <div v-if="recentComments.length > 0" class="recent-body">
        <el-table :data="recentComments" row-key="comment_id" style="width: 100%">
          <el-table-column label="评论内容" min-width="260">
            <template #default="{ row }">
              <span class="recent-content" :title="row.content">{{ row.content }}</span>
            </template>
          </el-table-column>
          <el-table-column label="用户" width="160">
            <template #default="{ row }">
              <div class="recent-user">
                <el-avatar :size="26" :src="row.user_avatar || undefined" class="recent-avatar">
                  {{ (row.user_name || '匿').slice(0, 1) }}
                </el-avatar>
                <div class="recent-user-info">
                  <div class="recent-user-name">{{ row.user_name || '匿名用户' }}</div>
                  <div class="recent-user-sub">{{ row.ip_label || '-' }}</div>
                </div>
              </div>
            </template>
          </el-table-column>
          <el-table-column label="所属作品" min-width="170">
            <template #default="{ row }">
              <div class="recent-video" :title="row.aweme_id">
                {{ row.video_desc || `作品 ${shortId(row.aweme_id)}` }}
              </div>
            </template>
          </el-table-column>
          <el-table-column label="所属任务" width="160">
            <template #default="{ row }">
              <div v-if="row.task_names.length" class="recent-tasks">
                <el-tag
                  v-for="(name, index) in row.task_names"
                  :key="name + index"
                  size="small"
                  effect="plain"
                  class="recent-task-tag pressable"
                  @click="goTask(row.task_ids[index])"
                >
                  {{ name }}
                </el-tag>
              </div>
              <span v-else class="recent-muted">-</span>
            </template>
          </el-table-column>
          <el-table-column label="点赞" width="72" align="right">
            <template #default="{ row }">
              <span class="num">{{ row.digg_count }}</span>
            </template>
          </el-table-column>
          <el-table-column label="时间" width="140">
            <template #default="{ row }">
              <span class="recent-time num">{{ formatTime(row.create_time) }}</span>
            </template>
          </el-table-column>
        </el-table>
      </div>
      <el-empty v-else description="暂无评论，去任务中心启动一个采集任务吧" :image-size="72" />
    </div>
  </div>
</template>

<style scoped>
.page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.metrics {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 16px;
}

.metric-card {
  display: flex;
  align-items: center;
  gap: 14px;
  padding: 18px;
  animation: card-in 0.5s var(--ease-ios) backwards;
  transition: transform var(--dur-mid) var(--ease-spring),
    box-shadow var(--dur-mid) var(--ease-ios), background var(--dur-mid) var(--ease-ios);
}

.metric-card:hover {
  transform: translateY(-3px);
}

@keyframes card-in {
  from {
    opacity: 0;
    transform: translateY(14px) scale(0.98);
  }
  to {
    opacity: 1;
    transform: translateY(0) scale(1);
  }
}

.metric-icon {
  display: flex;
  flex: 0 0 auto;
  align-items: center;
  justify-content: center;
  width: 46px;
  height: 46px;
  border-radius: 14px;
  border: 1px solid rgba(255, 255, 255, 0.65);
}

.metric-body {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
}

.metric-label {
  font-size: 13px;
  color: var(--text-secondary);
}

.metric-value {
  font-size: 25px;
  font-weight: 700;
  line-height: 1.1;
  letter-spacing: -0.03em;
  color: var(--text-primary);
}

.panels {
  display: grid;
  grid-template-columns: minmax(0, 2fr) minmax(0, 1fr);
  gap: 16px;
}

.chart-card {
  padding-bottom: 16px;
}

.chart {
  height: 300px;
  margin-top: 8px;
  padding: 0 8px;
}

.top-card {
  display: flex;
  flex-direction: column;
  padding-bottom: 12px;
}

.top-list {
  flex: 1;
  margin: 12px 0 0;
  padding: 0 12px;
  list-style: none;
}

.top-item {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 11px 8px;
  border-radius: 12px;
  border-bottom: 1px solid rgba(22, 24, 35, 0.05);
  transition: background var(--dur-fast) ease;
}

.top-item:hover {
  background: rgba(255, 255, 255, 0.55);
}

.top-item:last-child {
  border-bottom: none;
}

.rank {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  border-radius: 7px;
  background: rgba(22, 24, 35, 0.06);
  color: var(--text-secondary);
  font-size: 12px;
  font-weight: 700;
}

.rank-top {
  background: linear-gradient(135deg, #fe2c55, #ff6b8b);
  color: #fff;
  box-shadow: 0 4px 10px var(--brand-glow);
}

.top-info {
  flex: 1;
  min-width: 0;
}

.aweme {
  overflow: hidden;
  font-size: 13px;
  color: var(--text-primary);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.aweme-sub {
  margin-top: 2px;
  overflow: hidden;
  font-size: 12px;
  color: var(--text-secondary);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.count {
  font-size: 13px;
  font-weight: 600;
  color: var(--text-primary);
}

.recent-card {
  padding-bottom: 12px;
}

.recent-body {
  margin-top: 8px;
  padding: 0 8px;
}

.recent-content {
  display: block;
  overflow: hidden;
  color: var(--text-primary);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.recent-user {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.recent-avatar {
  flex: 0 0 auto;
  background: var(--brand-soft);
  color: var(--brand);
  font-size: 12px;
}

.recent-user-info {
  min-width: 0;
}

.recent-user-name {
  overflow: hidden;
  font-size: 13px;
  color: var(--text-primary);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.recent-user-sub {
  font-size: 12px;
  color: var(--text-secondary);
}

.recent-video {
  overflow: hidden;
  font-size: 13px;
  color: var(--text-primary);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.recent-tasks {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}

.recent-task-tag {
  cursor: pointer;
}

.recent-muted {
  color: var(--text-secondary);
}

.recent-time {
  font-size: 12px;
  color: var(--text-secondary);
}

@media (max-width: 1100px) {
  .metrics {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .panels {
    grid-template-columns: minmax(0, 1fr);
  }
}

@media (max-width: 560px) {
  .metrics {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 10px;
  }

  .metric-card {
    padding: 14px;
    gap: 10px;
  }

  .metric-icon {
    width: 38px;
    height: 38px;
    border-radius: 12px;
  }

  .metric-value {
    font-size: 20px;
  }
}
</style>
