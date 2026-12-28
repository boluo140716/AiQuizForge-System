<template>
  <div class="learning-page">
    <div class="learning-head learning-head-row">
      <div>
        <p class="qf-eyebrow">分析 / 学习分析</p>
        <h2 class="qf-title">学习分析</h2>
      </div>
      <el-button :loading="exporting" @click="handleExport">导出学习数据</el-button>
    </div>

    <el-card class="review-card">
      <div class="review-header">
        <div>
          <span class="review-title">今日复习</span>
          <span class="review-count">{{ dueCount }} 题到期</span>
        </div>
        <el-button
          type="primary"
          :loading="reviewing"
          :disabled="dueCount === 0"
          @click="startReview"
        >
          开始复习
        </el-button>
      </div>
    </el-card>

    <el-empty
      v-if="!loading && mastery.length === 0"
      description="还没有学习数据，先做一次测验吧"
    />

    <template v-else>
      <el-row :gutter="20">
        <el-col :xs="24" :md="12">
          <el-card class="chart-card">
            <template #header>
              <div class="chart-header">
                <span>知识点掌握度</span>
                <div class="chart-tools">
                  <el-select
                    v-model="notebookFilter"
                    size="small"
                    placeholder="全部笔记本"
                    clearable
                    class="notebook-select"
                    @change="onFilterChange"
                  >
                    <el-option
                      v-for="nb in notebookOptions"
                      :key="nb.id"
                      :label="nb.name"
                      :value="nb.id"
                    />
                  </el-select>
                  <el-radio-group v-model="masteryView" size="small" @change="onViewChange">
                    <el-radio-button value="radar">雷达</el-radio-button>
                    <el-radio-button value="bar">排行</el-radio-button>
                  </el-radio-group>
                </div>
              </div>
            </template>
            <div class="chart-meta">
              共 {{ filteredMastery.length }} 个知识点
              <template v-if="masteryView === 'radar' && filteredMastery.length > radarLimit">
                ，雷达图展示最薄弱的 {{ radarLimit }} 个；完整排序请切换到「排行」
              </template>
              <template v-else-if="masteryView === 'bar'">
                ，按掌握度升序、可上下滚动
                <template v-if="filteredMastery.length > barLimit">（仅显示前 {{ barLimit }} 个）</template>
              </template>
            </div>
            <div v-show="masteryView === 'radar'" ref="radarRef" class="chart"></div>
            <div v-show="masteryView === 'bar'" class="bar-scroll">
              <div ref="barRef" class="chart" :style="{ height: barHeight + 'px' }"></div>
            </div>
            <el-empty
              v-if="filteredMastery.length === 0"
              description="该范围内暂无掌握度数据"
              :image-size="70"
            />
          </el-card>
        </el-col>
        <el-col :xs="24" :md="12">
          <el-card class="chart-card">
            <template #header><span>答题正确率曲线</span></template>
            <div ref="lineRef" class="chart"></div>
          </el-card>
        </el-col>
      </el-row>

      <el-card class="weak-card">
        <template #header>
          <div class="weak-header">
            <span>薄弱知识点（掌握度 &lt; 50%）</span>
            <el-button type="primary" :loading="starting" @click="startAdaptive">
              针对练习
            </el-button>
          </div>
        </template>

        <el-table v-if="weakKps.length" :data="weakKps">
          <el-table-column prop="kp_name" label="知识点" />
          <el-table-column label="掌握度" width="180">
            <template #default="{ row }">
              <el-progress :percentage="Math.round(row.p_mastery * 100)" :stroke-width="10" />
            </template>
          </el-table-column>
          <el-table-column prop="attempts" label="作答次数" width="100" />
          <el-table-column prop="correct" label="答对次数" width="100" />
        </el-table>
        <el-empty v-else description="没有薄弱知识点，继续保持！" :image-size="80" />
      </el-card>
    </template>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onBeforeUnmount, nextTick } from 'vue'
import { useRouter } from 'vue-router'
import * as echarts from 'echarts'
import { ElMessage } from 'element-plus'
import {
  getMastery, getLearningCurve, generateAdaptiveQuiz,
  getReviewDue, startReviewPractice, exportLearningData,
} from '@/api'

const router = useRouter()
const mastery = ref([])
const curve = ref([])
const loading = ref(true)
const starting = ref(false)
const reviewing = ref(false)
const exporting = ref(false)
const dueCount = ref(0)
const radarRef = ref(null)
const lineRef = ref(null)
const barRef = ref(null)
let radarChart = null
let lineChart = null
let barChart = null

// 知识点可能几十上百个：雷达最多 8 维，其余用排行图与下表承载
const radarLimit = 8
const barLimit = 100
const rowHeight = 30
const masteryView = ref('radar')
const notebookFilter = ref('')

const barRows = computed(() =>
  [...filteredMastery.value]
    .sort((a, b) => a.p_mastery - b.p_mastery)
    .slice(0, barLimit)
)
// 每行 30px 撑高图表，外层容器固定高度负责滚动
const barHeight = computed(() => Math.max(300, barRows.value.length * rowHeight + 24))

const notebookOptions = computed(() => {
  const map = new Map()
  mastery.value.forEach(m => {
    if (m.notebook_id) map.set(m.notebook_id, m.notebook_name || `笔记本 ${m.notebook_id}`)
  })
  return [...map.entries()].map(([id, name]) => ({ id, name }))
})

const filteredMastery = computed(() =>
  notebookFilter.value
    ? mastery.value.filter(m => m.notebook_id === notebookFilter.value)
    : mastery.value
)

const radarKps = computed(() =>
  [...filteredMastery.value].sort((a, b) => a.p_mastery - b.p_mastery).slice(0, radarLimit)
)

const weakKps = computed(() =>
  filteredMastery.value
    .filter(m => m.p_mastery < 0.5)
    .sort((a, b) => a.p_mastery - b.p_mastery)
)

const renderRadar = () => {
  if (!radarRef.value || radarKps.value.length === 0) return
  if (!radarChart) radarChart = echarts.init(radarRef.value)
  const rows = radarKps.value
  radarChart.setOption({
    color: ['#1F5C4A'],
    tooltip: {
      formatter: () => rows
        .map(m => `${m.kp_name}：${Math.round(m.p_mastery * 100)}%（作答 ${m.attempts} 次）`)
        .join('<br/>'),
    },
    radar: {
      indicator: rows.map(m => ({ name: m.kp_name, max: 1 })),
      radius: '62%',
      splitNumber: 4,
      axisName: { color: '#6E7A73', fontSize: 11 },
      splitLine: { lineStyle: { color: '#D5DDD6' } },
      splitArea: { areaStyle: { color: ['rgba(255,255,255,0)', 'rgba(31,92,74,0.03)'] } },
      axisLine: { lineStyle: { color: '#D5DDD6' } },
    },
    series: [{
      type: 'radar',
      data: [{
        value: rows.map(m => Number(m.p_mastery.toFixed(3))),
        name: '掌握度',
        areaStyle: { color: 'rgba(31,92,74,0.16)' },
        lineStyle: { width: 2, color: '#1F5C4A' },
        itemStyle: { color: '#1F5C4A' },
      }],
    }],
  }, true)
}

const renderBar = () => {
  if (!barRef.value) return
  if (!barChart) barChart = echarts.init(barRef.value)
  const rows = barRows.value
  barChart.setOption({
    color: ['#1F5C4A'],
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'shadow' },
      formatter: params => {
        const r = rows[params[0].dataIndex]
        return `${r.kp_name}<br/>掌握度 ${Math.round(r.p_mastery * 100)}%`
          + `<br/>作答 ${r.attempts} 次 / 答对 ${r.correct} 次`
      },
    },
    grid: { left: 128, right: 52, top: 8, bottom: 24 },
    xAxis: {
      type: 'value', min: 0, max: 100,
      axisLabel: { formatter: '{value}%', color: '#6E7A73' },
      splitLine: { lineStyle: { color: '#E2E8E3' } },
    },
    yAxis: {
      type: 'category',
      inverse: true,
      data: rows.map(r => (r.kp_name.length > 11 ? r.kp_name.slice(0, 11) + '…' : r.kp_name)),
      axisLabel: { color: '#6E7A73', fontSize: 11 },
      axisLine: { lineStyle: { color: '#D5DDD6' } },
    },
    series: [{
      type: 'bar',
      data: rows.map(r => Math.round(r.p_mastery * 100)),
      barMaxWidth: 14,
      itemStyle: { color: '#1F5C4A', borderRadius: [0, 2, 2, 0] },
      label: { show: true, position: 'right', formatter: '{c}%', color: '#6E7A73', fontSize: 11 },
    }],
  }, true)
  barChart.resize()
}

// 只渲染当前可见视图：隐藏容器上初始化 echarts 会拿到 0 宽高
const renderActive = () => {
  if (masteryView.value === 'radar') {
    barChart?.dispose()
    barChart = null
    renderRadar()
  } else {
    radarChart?.dispose()
    radarChart = null
    renderBar()
  }
}

const onViewChange = () => nextTick(renderActive)
const onFilterChange = () => nextTick(renderActive)

const renderLine = () => {
  if (!lineRef.value) return
  if (!lineChart) lineChart = echarts.init(lineRef.value)
  lineChart.setOption({
    color: ['#1F5C4A'],
    tooltip: {
      trigger: 'axis',
      formatter: params => `第 ${params[0].axisValue} 次：${params[0].data}%`,
    },
    grid: { left: 44, right: 20, top: 30, bottom: 34 },
    xAxis: {
      type: 'category',
      data: curve.value.map(r => r.index),
      name: '答题次数',
      axisLine: { lineStyle: { color: '#D5DDD6' } },
      axisLabel: { color: '#6E7A73' },
    },
    yAxis: {
      type: 'value',
      min: 0,
      max: 100,
      axisLabel: { formatter: '{value}%', color: '#6E7A73' },
      splitLine: { lineStyle: { color: '#E2E8E3' } },
    },
    series: [{
      type: 'line',
      data: curve.value.map(r => Math.round(r.correct_rate * 100)),
      smooth: true,
      symbolSize: 6,
      lineStyle: { width: 2, color: '#1F5C4A' },
      itemStyle: { color: '#1F5C4A' },
      areaStyle: { color: 'rgba(31,92,74,0.12)' },
    }],
  })
}

const load = async () => {
  loading.value = true
  try {
    const [m, c, d] = await Promise.all([
      getMastery(), getLearningCurve(), getReviewDue(),
    ])
    mastery.value = m.data.mastery || []
    curve.value = c.data.curve || []
    dueCount.value = d.data.due_count || 0
    await nextTick()
    renderActive()
    renderLine()
  } catch (e) {
    ElMessage.error('加载学习数据失败')
  } finally {
    loading.value = false
  }
}

const startAdaptive = async () => {
  starting.value = true
  try {
    const res = await generateAdaptiveQuiz({ count: 5 })
    router.push('/quiz/' + res.data.practice_quiz_id)
  } catch (e) {
    ElMessage.error(e.response?.data?.detail || '暂无可练习的题目')
  } finally {
    starting.value = false
  }
}

const handleExport = async () => {
  exporting.value = true
  try {
    const res = await exportLearningData()
    const blob = new Blob([res.data], { type: 'application/json' })
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = `quizforge-learning-${new Date().toISOString().slice(0, 10)}.json`
    document.body.appendChild(link)
    link.click()
    link.remove()
    URL.revokeObjectURL(url)
    ElMessage.success('学习数据已开始下载')
  } catch (e) {
    ElMessage.error('导出失败，请稍后重试')
  } finally {
    exporting.value = false
  }
}

const startReview = async () => {  reviewing.value = true
  try {
    const res = await startReviewPractice(10)
    router.push('/quiz/' + res.data.practice_quiz_id)
  } catch (e) {
    ElMessage.error(e.response?.data?.detail || '暂无可复习的题目')
  } finally {
    reviewing.value = false
  }
}

const handleResize = () => {
  radarChart?.resize()
  barChart?.resize()
  lineChart?.resize()
}

onMounted(() => {
  load()
  window.addEventListener('resize', handleResize)
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', handleResize)
  radarChart?.dispose()
  barChart?.dispose()
  lineChart?.dispose()
})
</script>

<style scoped>
.learning-page {
  padding: 24px;
}
.page-title {
  margin: 0 0 20px;
}
.chart-card {
  margin-bottom: 20px;
}
.chart-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.chart-tools {
  display: flex;
  align-items: center;
  gap: 8px;
}
.notebook-select {
  width: 132px;
}
.chart-meta {
  font-size: 12px;
  color: #8a938d;
  margin: 0 0 4px;
}
.bar-scroll {
  max-height: 360px;
  overflow-y: auto;
  overflow-x: hidden;
  padding-right: 4px;
}
.bar-scroll::-webkit-scrollbar {
  width: 8px;
}
.bar-scroll::-webkit-scrollbar-thumb {
  background: #d5ddd6;
  border-radius: 4px;
}
.bar-scroll::-webkit-scrollbar-track {
  background: transparent;
}
.chart {
  width: 100%;
  height: 360px;
}
.weak-card {
  margin-top: 4px;
}
.weak-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.review-card {
  margin-bottom: 20px;
}
.review-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.review-title {
  font-weight: 600;
  margin-right: 12px;
}
.review-count {
  color: #909399;
  font-size: 14px;
}
</style>

<style scoped>
/* ===== study desk ===== */
.learning-page {
  padding: 0;
}

.learning-head {
  margin-bottom: 24px;
}

.learning-head-row {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 12px;
}

.chart-card,
.weak-card,
.review-card {
  position: relative;
  border: 1px solid var(--qf-line);
  border-radius: 3px;
  background: var(--qf-surface);
  box-shadow: none;
}

.chart-card::before,
.weak-card::before,
.review-card::before {
  content: "";
  position: absolute;
  top: -1px;
  left: 18px;
  width: 48px;
  height: 4px;
  background: var(--qf-primary);
}

.review-card::before {
  background: var(--qf-accent);
}

.chart {
  height: 340px;
}

.weak-header {
  font-weight: 700;
}

.review-title {
  font-weight: 800;
  letter-spacing: -0.02em;
}

.review-count {
  font-family: var(--qf-mono);
  font-size: 11px;
  letter-spacing: 0.04em;
  color: var(--qf-muted);
}

@media (max-width: 768px) {
  .learning-page {
    padding: 0;
  }

  .chart {
    height: 280px;
  }
}
</style>
