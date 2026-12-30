<template>
  <div class="learning-page">
    <div class="learning-head learning-head-row">
      <div>
        <p class="qf-eyebrow">分析 / 学习分析</p>
        <h2 class="qf-title">学习分析</h2>
      </div>
      <div class="learning-head-actions">
        <input
          ref="importInput"
          type="file"
          accept=".json,application/json"
          class="hidden-file-input"
          @change="handleImportBackup"
        />
        <el-button :loading="importing" @click="importInput?.click()">导入备份</el-button>
        <el-button :loading="exporting" @click="handleExport">导出学习数据</el-button>
      </div>
    </div>

    <div v-if="!loading" class="overview-grid">
      <div class="metric-card">
        <span class="metric-label">正式测验</span>
        <strong class="metric-value">{{ overview.total_quizzes ?? 0 }}</strong>
        <span class="metric-sub">次</span>
      </div>
      <div class="metric-card">
        <span class="metric-label">总作答数</span>
        <strong class="metric-value">{{ overview.total_answers ?? 0 }}</strong>
        <span class="metric-sub">题</span>
      </div>
      <div class="metric-card">
        <span class="metric-label">平均正确率</span>
        <strong class="metric-value">{{ (overview.avg_correct_rate_pct ?? 0).toFixed(1) }}%</strong>
        <span class="metric-sub">正式测验加权</span>
      </div>
      <div class="metric-card">
        <span class="metric-label">已掌握知识点</span>
        <strong class="metric-value">{{ overview.mastered_kps ?? 0 }}</strong>
        <span class="metric-sub">/ {{ overview.total_kps ?? 0 }}</span>
      </div>
      <div class="metric-card">
        <span class="metric-label">薄弱知识点</span>
        <strong class="metric-value">{{ overview.weak_kps ?? 0 }}</strong>
        <span class="metric-sub">掌握度 &lt; 50%</span>
      </div>
      <div class="metric-card">
        <span class="metric-label">今日到期复习</span>
        <strong class="metric-value">{{ overview.due_count ?? dueCount }}</strong>
        <span class="metric-sub">题</span>
      </div>
      <p v-if="overview.scope_note" class="overview-note">{{ overview.scope_note }}</p>
    </div>

    <el-card class="review-card">
      <div class="review-header">
        <div class="review-info">
          <span class="review-title">今日复习</span>
          <span class="review-count">共 {{ dueCount }} 题到期</span>
          <el-select
            v-model="reviewNotebookFilter"
            size="small"
            class="review-notebook-select"
            placeholder="全部笔记本"
            clearable
            aria-label="按笔记本筛选复习"
            @change="refreshReviewDue"
          >
            <el-option
              v-for="nb in reviewNotebookOptions"
              :key="nb.id"
              :label="nb.name"
              :value="nb.id"
            />
          </el-select>
          <el-select
            v-if="dueCount > 0"
            v-model="reviewCount"
            size="small"
            class="review-count-select"
            aria-label="本次复习题数"
          >
            <el-option
              v-for="n in reviewOptions"
              :key="n"
              :label="`本次 ${n} 题`"
              :value="n"
            />
          </el-select>
          <span v-if="reviewHasMore" class="review-hint">
            优先展示前 {{ reviewReturnedCount }} 题，答完自动进入下一批
          </span>
        </div>
        <el-button
          type="primary"
          :loading="reviewing"
          :disabled="dueCount === 0"
          @click="startReview"
        >
          开始复习{{ dueCount > 0 ? `（${reviewCount} 题）` : '' }}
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
            <template #header>
              <div class="chart-header">
                <span>答题正确率曲线</span>
                <div class="chart-tools">
                  <el-select
                    v-model="curveDays"
                    size="small"
                    class="curve-days-select"
                    @change="loadCurve"
                  >
                    <el-option label="近 7 天" value="7" />
                    <el-option label="近 30 天" value="30" />
                    <el-option label="近 90 天" value="90" />
                    <el-option label="全部" value="all" />
                  </el-select>
                  <el-switch
                    v-model="includePractice"
                    size="small"
                    active-text="含练习卷"
                    @change="loadCurve"
                  />
                </div>
              </div>
            </template>
            <div class="chart-meta curve-meta">
              <span v-if="curve.length" :class="['trend-tag', `trend-${curveTrend.direction}`]">
                趋势 {{ curveTrend.delta_pct_points > 0 ? '+' : '' }}{{ curveTrend.delta_pct_points.toFixed(1) }} pp
              </span>
              <span>{{ curveScopeNote }}</span>
            </div>
            <div ref="lineRef" class="chart"></div>
          </el-card>
        </el-col>
      </el-row>

      <el-card class="weak-card">
        <template #header>
          <div class="weak-header">
            <div>
              <span>薄弱知识点（掌握度 &lt; 50%）</span>
              <p class="weak-hint">
                按样本量置信度分组：作答 ≥ 5 次的稳定项优先，冷启动样本不足项排后并标注；
                「针对练习」继承当前笔记本筛选并侧重薄弱点。
              </p>
            </div>
            <el-button type="primary" :loading="starting" @click="startAdaptive">
              针对练习{{ notebookFilter ? '（当前笔记本）' : '' }}
            </el-button>
          </div>
        </template>

        <el-table v-if="weakKps.length" :data="weakKps">
          <el-table-column prop="kp_name" label="知识点" />
          <el-table-column label="掌握度" width="180">
            <template #default="{ row }">
              <el-progress
                :percentage="pct(row.p_mastery)"
                :stroke-width="10"
                :format="v => Number(v).toFixed(1) + '%'"
              />
            </template>
          </el-table-column>
          <el-table-column label="置信度" width="150">
            <template #default="{ row }">
              <el-tag :type="confidenceTagType(row)" size="small">
                {{ (row.confidence * 100).toFixed(1) }}% · {{ confidenceText(row) }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="attempts" label="作答次数" width="100" />
          <el-table-column prop="correct" label="答对次数" width="100" />
          <el-table-column label="最近更新" width="170">
            <template #default="{ row }">{{ formatTime(row.updated_at) }}</template>
          </el-table-column>
        </el-table>
        <el-empty v-else description="没有薄弱知识点，继续保持！" :image-size="80" />
      </el-card>
    </template>
  </div>
</template>

<script setup>
import { ref, computed, watch, onMounted, onBeforeUnmount, nextTick } from 'vue'
import { useRouter } from 'vue-router'
import * as echarts from 'echarts'
import { ElMessage } from 'element-plus'
import {
  getMastery, getLearningOverview, getLearningCurve, generateAdaptiveQuiz,
  getReviewDue, startReviewPractice, exportLearningData, importLearningData,
} from '@/api'
import { downloadBlobResponse, localTimestamp } from '@/utils/download'

const router = useRouter()
const mastery = ref([])
const overview = ref({})
const curve = ref([])
const curveTrend = ref({ direction: 'flat', delta_pct_points: 0 })
const curveScopeNote = ref('')
const loading = ref(true)
const starting = ref(false)
const reviewing = ref(false)
const exporting = ref(false)
const importing = ref(false)
const importInput = ref(null)
const dueCount = ref(0)
const reviewCount = ref(10)
const reviewNotebookFilter = ref('')
const reviewItems = ref([])
const reviewReturnedCount = ref(0)
const reviewHasMore = ref(false)
const radarRef = ref(null)
const lineRef = ref(null)
const barRef = ref(null)
let radarChart = null
let lineChart = null
let barChart = null

const pct = v => Number(((v || 0) * 100).toFixed(1))
const fmtPct = v => pct(v).toFixed(1)
const formatTime = iso => (iso ? String(iso).slice(0, 16).replace('T', ' ') : '-')
const confidenceText = row => (
  row.confidence_label === 'high' ? '高' : (row.confidence_label === 'medium' ? '中' : '样本不足')
)
const confidenceTagType = row => (
  row.confidence_label === 'high' ? 'success' : (row.confidence_label === 'medium' ? 'warning' : 'info')
)

// 知识点可能几十上百个：雷达最多 8 维，其余用排行图与下表承载
const radarLimit = 8
const barLimit = 100
const rowHeight = 30
const masteryView = ref('radar')
const notebookFilter = ref('')
const includePractice = ref(false)
const curveDays = ref('all')

const reviewOptions = computed(() => {
  const cap = Math.min(50, dueCount.value)
  if (cap <= 0) return []
  return [...new Set([Math.min(5, cap), Math.min(10, cap), Math.min(20, cap), cap])]
    .sort((a, b) => a - b)
})
const reviewNotebookOptions = computed(() => {
  const map = new Map()
  reviewItems.value.forEach(item => {
    if (item.notebook_id) map.set(item.notebook_id, item.notebook_name || `笔记本 ${item.notebook_id}`)
  })
  return [...map.entries()].map(([id, name]) => ({ id, name }))
})
watch(dueCount, v => {
  if (v > 0 && reviewCount.value > v) reviewCount.value = v
})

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
    .sort((a, b) => {
      const aStable = a.attempts >= 5 ? 1 : 0
      const bStable = b.attempts >= 5 ? 1 : 0
      if (aStable !== bStable) return bStable - aStable
      return a.p_mastery - b.p_mastery || b.attempts - a.attempts
    })
)

const radarTooltip = m =>
  `${m.kp_name}：${fmtPct(m.p_mastery)}%`
  + `<br/>作答 ${m.attempts} 次 / 答对 ${m.correct} 次`
  + `<br/>置信度 ${fmtPct(m.confidence ?? 0)}%（${confidenceText(m)}）`

const renderRadar = () => {
  if (!radarRef.value || radarKps.value.length === 0) return
  if (!radarChart) radarChart = echarts.init(radarRef.value)
  const rows = radarKps.value
  radarChart.setOption({
    color: ['#1F5C4A'],
    tooltip: {
      trigger: 'item',
      // 只展示当前悬停的知识点，不再一次列出全部 8 维
      formatter: params => (params.seriesType === 'scatter' && params.data?.kp)
        ? radarTooltip(params.data.kp)
        : '',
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
    }, {
      type: 'scatter',
      coordinateSystem: 'radar',
      symbolSize: 9,
      data: rows.map((m, i) => ({
        value: [Number(m.p_mastery.toFixed(3)), i],
        name: m.kp_name,
        kp: m,
      })),
      itemStyle: { color: '#1F5C4A' },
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
        return `${r.kp_name}<br/>掌握度 ${fmtPct(r.p_mastery)}%`
          + `<br/>作答 ${r.attempts} 次 / 答对 ${r.correct} 次`
          + `<br/>置信度 ${fmtPct(r.confidence ?? 0)}%（${confidenceText(r)}）`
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
      data: rows.map(r => pct(r.p_mastery)),
      barMaxWidth: 14,
      itemStyle: { color: '#1F5C4A', borderRadius: [0, 2, 2, 0] },
      label: {
        show: true, position: 'right',
        formatter: p => Number(p.data).toFixed(1) + '%',
        color: '#6E7A73', fontSize: 11,
      },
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
const onFilterChange = () => {
  nextTick(renderActive)
  loadCurve()
}

const renderLine = () => {
  if (!lineRef.value) return
  if (!lineChart) lineChart = echarts.init(lineRef.value)
  lineChart.setOption({
    color: ['#1F5C4A'],
    tooltip: {
      trigger: 'axis',
      formatter: params => {
        const r = curve.value[params[0].dataIndex]
        const tag = r && r.quiz_type === 'practice' ? '（练习卷）' : ''
        const rate = r ? fmtPct(r.correct_rate) : params[0].data
        return `第 ${params[0].axisValue} 次${tag}：${rate}%`
      },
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
      data: curve.value.map(r => pct(r.correct_rate)),
      smooth: true,
      symbolSize: 6,
      lineStyle: { width: 2, color: '#1F5C4A' },
      itemStyle: { color: '#1F5C4A' },
      areaStyle: { color: 'rgba(31,92,74,0.12)' },
    }],
  })
}

const loadCurve = async () => {
  try {
    const params = { days: curveDays.value }
    if (notebookFilter.value) params.notebook_id = notebookFilter.value
    const c = await getLearningCurve(includePractice.value, params)
    curve.value = c.data.curve || []
    curveTrend.value = c.data.trend || { direction: 'flat', delta_pct_points: 0 }
    curveScopeNote.value = c.data.scope_note || ''
    await nextTick()
    renderLine()
  } catch (e) {
    ElMessage.error('加载正确率曲线失败')
  }
}

const refreshReviewDue = async () => {
  const params = reviewNotebookFilter.value
    ? { notebook_id: reviewNotebookFilter.value }
    : {}
  const d = await getReviewDue(params)
  reviewItems.value = d.data.items || []
  dueCount.value = d.data.due_count || 0
  reviewReturnedCount.value = d.data.returned_count ?? reviewItems.value.length
  reviewHasMore.value = !!d.data.has_more
  if (dueCount.value > 0 && reviewCount.value > dueCount.value) {
    reviewCount.value = Math.min(10, dueCount.value)
  }
}

const load = async () => {
  loading.value = true
  try {
    const params = { days: curveDays.value }
    if (notebookFilter.value) params.notebook_id = notebookFilter.value
    const [m, o, c] = await Promise.all([
      getMastery(), getLearningOverview(),
      getLearningCurve(includePractice.value, params),
    ])
    mastery.value = m.data.mastery || []
    overview.value = o.data || {}
    curve.value = c.data.curve || []
    curveTrend.value = c.data.trend || { direction: 'flat', delta_pct_points: 0 }
    curveScopeNote.value = c.data.scope_note || ''
    await refreshReviewDue()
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
    const payload = {
      count: 5,
      focus: 'weak',
      ...(notebookFilter.value ? { notebook_id: notebookFilter.value } : {}),
    }
    const idemKey = crypto.randomUUID?.() || `${Date.now()}-${Math.random().toString(16).slice(2)}`
    const res = await generateAdaptiveQuiz(payload, idemKey)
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
    downloadBlobResponse(res, `quizforge-learning-export-${localTimestamp()}.json`)
    ElMessage.success('学习数据已开始下载')
  } catch (e) {
    ElMessage.error('导出失败，请稍后重试')
  } finally {
    exporting.value = false
  }
}

const handleImportBackup = async (event) => {
  const file = event.target.files?.[0]
  if (!file) return
  if (file.size > 10 * 1024 * 1024) {
    ElMessage.error('备份文件不超过 10MB')
    event.target.value = ''
    return
  }
  importing.value = true
  try {
    const text = await file.text()
    const payload = JSON.parse(text)
    const res = await importLearningData(payload)
    if (res.data.already_imported) {
      ElMessage.info('该备份已导入过')
    } else {
      const c = res.data.counts || {}
      ElMessage.success(
        `已回灌 ${c.notes || 0} 篇笔记、${c.questions || 0} 道题、${c.attempts || 0} 条答题记录`
      )
      await load()
    }
  } catch (e) {
    ElMessage.error(e.response?.data?.detail || '备份文件格式不正确或导入失败')
  } finally {
    importing.value = false
    event.target.value = ''
  }
}

const startReview = async () => {
  if (reviewing.value) return
  reviewing.value = true
  const idemKey = crypto.randomUUID?.() || `${Date.now()}-${Math.random().toString(16).slice(2)}`
  try {
    const params = reviewNotebookFilter.value
      ? { notebook_id: reviewNotebookFilter.value }
      : {}
    const res = await startReviewPractice(reviewCount.value, idemKey, params)
    if (res.data.resumed) ElMessage.info('已恢复未完成的复习卷')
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
.curve-days-select {
  width: 96px;
}
.chart-meta {
  font-size: 12px;
  color: #8a938d;
  margin: 0 0 4px;
}
.curve-meta {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.trend-tag {
  font-family: var(--qf-mono);
  font-size: 11px;
  padding: 1px 6px;
  border: 1px solid var(--qf-line);
  color: var(--qf-muted);
}
.trend-up {
  color: #1f5c4a;
  border-color: #9fc2b3;
}
.trend-down {
  color: #a0483d;
  border-color: #d9b2ac;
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
  gap: 12px;
}
.weak-hint {
  margin: 4px 0 0;
  font-size: 12px;
  font-weight: 400;
  color: var(--qf-muted);
}
.review-card {
  margin-bottom: 20px;
}
.review-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.review-info {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.review-count-select {
  width: 118px;
}
.review-notebook-select {
  width: 150px;
}
.review-hint {
  font-size: 11px;
  color: var(--qf-muted);
}
.overview-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: 12px;
  margin-bottom: 20px;
}
.metric-card {
  border: 1px solid var(--qf-line);
  border-radius: 3px;
  background: var(--qf-surface);
  padding: 14px 16px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.metric-label {
  font-size: 12px;
  color: var(--qf-muted);
}
.metric-value {
  font-family: var(--qf-mono);
  font-size: 22px;
  line-height: 1.2;
}
.metric-sub {
  font-size: 11px;
  color: var(--qf-muted);
}
.overview-note {
  grid-column: 1 / -1;
  margin: 0;
  font-size: 12px;
  color: var(--qf-muted);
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

.learning-head-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}

.hidden-file-input {
  display: none;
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

  .weak-header {
    flex-direction: column;
    align-items: flex-start;
  }
}
</style>
