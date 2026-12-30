<template>
  <div class="note-list-page">
    <div class="page-header">
      <div>
        <p class="qf-eyebrow">笔记 / 笔记库</p>
        <h2 class="qf-title">我的笔记</h2>
      </div>
    </div>

    <!-- 工具栏 -->
    <div class="toolbar">
      <div class="toolbar-left">
        <el-select
          v-model="store.currentNotebookId"
          placeholder="全部笔记"
          clearable
          @change="handleNotebookChange"
          style="width: 160px;"
        >
          <el-option
            v-for="nb in notebooks"
            :key="nb.id"
            :label="nb.name"
            :value="nb.id"
          />
        </el-select>
        <el-input
          v-model="searchKeyword"
          placeholder="搜索全部笔记..."
          clearable
          @input="debouncedFetch"
          style="width: 240px;"
          :prefix-icon="Search"
        />
        <el-select
          v-model="tagFilter"
          placeholder="全部标签"
          clearable
          @change="handleFilterChange"
          style="width: 150px;"
        >
          <el-option
            v-for="t in tagOptions"
            :key="t.name"
            :label="`${t.name} (${t.count})`"
            :value="t.name"
          />
        </el-select>
        <el-select v-model="sortBy" style="width: 130px;" @change="handleFilterChange">
          <el-option label="置顶优先" value="pinned" />
          <el-option label="最近更新" value="updated" />
          <el-option label="最近创建" value="created" />
          <el-option label="按标题" value="title" />
        </el-select>
      </div>
      <div class="toolbar-right">
        <el-button @click="toggleBatchMode">
          {{ batchMode ? '退出批量' : '批量管理' }}
        </el-button>
        <el-button type="success" :loading="adaptiveLoading" @click="openAdaptiveDialog">
          自适应练习
        </el-button>
        <el-button type="primary" @click="$router.push('/notes/new')">
          <el-icon><Plus /></el-icon>
          新建笔记
        </el-button>
      </div>
    </div>

    <p v-if="searchKeyword" class="search-scope">正在全部笔记本中搜索“{{ searchKeyword }}”，共 {{ total }} 条结果</p>

    <!-- 批量操作栏 -->
    <div v-if="batchMode" class="batch-bar">
      <el-checkbox v-model="allChecked" @change="toggleAll">全选本页</el-checkbox>
      <span class="batch-count">已选 {{ selectedIds.length }} 篇</span>
      <el-button size="small" :disabled="!selectedIds.length" @click="openBulkMove">移动到笔记本</el-button>
      <el-button size="small" :disabled="!selectedIds.length" @click="bulkTagVisible = true">添加标签</el-button>
      <el-button size="small" type="danger" :disabled="!selectedIds.length" @click="handleBulkDelete">批量删除</el-button>
    </div>

    <!-- 笔记卡片列表 -->
    <div v-loading="loading" class="notes-container">
      <el-row :gutter="20">
        <el-col
          v-for="note in notes"
          :key="note.id"
          :xs="24"
          :sm="12"
          :md="8"
          :lg="6"
          style="margin-bottom: 20px;"
        >
          <el-card
            shadow="hover"
            class="note-card"
            :class="{ selected: selectedIds.includes(note.id) }"
            @click="handleCardClick(note)"
          >
            <div class="note-card-header">
              <el-checkbox
                v-if="batchMode"
                :model-value="selectedIds.includes(note.id)"
                class="batch-check"
                @click.stop
                @change="toggleSelect(note.id)"
              />
              <h3 class="note-title">{{ note.title }}</h3>
              <el-tag v-if="note.is_pinned" size="small" type="warning" effect="plain" class="pin-tag">置顶</el-tag>
              <el-dropdown
                trigger="click"
                @command="(cmd) => handleNoteCommand(cmd, note)"
                @click.stop
              >
                <el-icon class="more-icon"><MoreFilled /></el-icon>
                <template #dropdown>
                  <el-dropdown-menu>
                    <el-dropdown-item command="pin">{{ note.is_pinned ? '取消置顶' : '置顶' }}</el-dropdown-item>
                    <el-dropdown-item command="delete">删除</el-dropdown-item>
                  </el-dropdown-menu>
                </template>
              </el-dropdown>
            </div>
            <p class="note-meta">
              <el-tag size="small" type="info">{{ note.notebook_name }}</el-tag>
              <span class="date">{{ formatDate(note.updated_at) }}</span>
            </p>
            <p v-if="note.snippet" class="note-snippet" @click.stop v-html="note.snippet"></p>
            <div class="note-tags" v-if="note.tags?.length">
              <el-tag
                v-for="tag in note.tags"
                :key="tag"
                size="small"
                type="info"
                effect="plain"
                class="tag-clickable"
                @click.stop="applyTagFilter(tag)"
              >
                {{ tag }}
              </el-tag>
            </div>
            <div class="note-card-actions" @click.stop>
              <el-button type="primary" link size="small" @click="startGenerate(note)">
                <el-icon><MagicStick /></el-icon>
                生成测验
              </el-button>
            </div>
          </el-card>
        </el-col>
      </el-row>

      <el-empty
        v-if="!loading && notes.length === 0"
        :description="hasFilter ? '没有符合条件的笔记，换个关键词或筛选试试' : '还没有笔记，去创建第一篇吧'"
      >
        <el-button v-if="hasFilter" @click="clearFilters">清空筛选</el-button>
        <el-button v-else type="primary" @click="$router.push('/notes/new')">
          创建笔记
        </el-button>
      </el-empty>
    </div>

    <!-- 分页 -->
    <div class="pagination-wrap" v-if="total > pageSize">
      <el-pagination
        v-model:current-page="page"
        :page-size="pageSize"
        :total="total"
        layout="prev, pager, next, total"
        @current-change="fetchNotes"
      />
    </div>

    <!-- 批量移动 -->
    <el-dialog v-model="bulkMoveVisible" title="移动到笔记本" width="400px">
      <el-select v-model="bulkMoveTarget" placeholder="选择目标笔记本" style="width: 100%">
        <el-option v-for="nb in notebooks" :key="nb.id" :label="nb.name" :value="nb.id" />
      </el-select>
      <template #footer>
        <el-button @click="bulkMoveVisible = false">取消</el-button>
        <el-button type="primary" :loading="bulkWorking" @click="handleBulkMove">确定移动</el-button>
      </template>
    </el-dialog>

    <!-- 批量添加标签 -->
    <el-dialog v-model="bulkTagVisible" title="批量添加标签" width="400px" @closed="bulkTagInput = ''">
      <el-input v-model="bulkTagInput" placeholder="多个标签用逗号分隔，如：重点, 复习" />
      <template #footer>
        <el-button @click="bulkTagVisible = false">取消</el-button>
        <el-button type="primary" :loading="bulkWorking" @click="handleBulkTag">确定添加</el-button>
      </template>
    </el-dialog>

    <!-- 列表内直接出题：选择题量与题型分配 -->
    <QuizConfigDialog
      v-model="generateDialogVisible"
      :initial-count="5"
      @submit="handleGenerateSubmit"
    />

    <!-- 列表内出题进度 -->
    <el-dialog
      v-model="progressVisible"
      title="生成测验"
      width="520px"
      :close-on-click-modal="false"
      :show-close="false"
      :close-on-press-escape="false"
    >
      <div class="gen-progress">
        <p class="gen-progress-title">{{ generateTarget?.title || '' }}</p>
        <p class="gen-progress-hint">{{ progressMessage || '已提交任务，等待处理…' }}</p>
        <el-progress
          v-if="progressTotal > 0"
          :percentage="progressPercent"
          :stroke-width="8"
          :show-text="false"
        />
        <el-steps :active="progressActive" finish-status="success" align-center class="gen-steps">
          <el-step title="抽取知识点" />
          <el-step title="生成题目" />
          <el-step title="保存题目" />
          <el-step title="完成" />
        </el-steps>
        <p v-if="progressError" class="gen-progress-error">{{ progressError }}</p>
      </div>
      <template #footer>
        <el-button v-if="generatingQuiz" @click="closeProgress">后台运行</el-button>
        <el-button v-else @click="closeProgress">关闭</el-button>
      </template>
    </el-dialog>

    <!-- 自适应练习配置 -->
    <el-dialog v-model="adaptiveDialogVisible" title="自适应练习" width="460px" align-center>
      <div class="adaptive-config">
        <div class="config-row">
          <span class="config-label">题量</span>
          <el-input-number v-model="adaptiveForm.count" :min="1" :max="20" size="small" />
          <span class="config-hint">题（1—20）</span>
        </div>
        <div class="config-row">
          <span class="config-label">范围</span>
          <el-select v-model="adaptiveForm.scope" size="small" style="width: 230px">
            <el-option label="全库抽题" value="all" />
            <el-option v-if="store.currentNotebookId" label="当前笔记本（跨笔记）" value="notebook" />
          </el-select>
        </div>
        <div class="config-row">
          <span class="config-label">侧重</span>
          <el-select v-model="adaptiveForm.focus" size="small" style="width: 230px">
            <el-option label="综合均衡（ZPD + 覆盖）" value="balanced" />
            <el-option label="薄弱巩固（偏向未掌握点）" value="weak" />
            <el-option label="错题优先（加权历史错题）" value="wrong" />
          </el-select>
        </div>
        <div class="config-row">
          <span class="config-label">题型</span>
          <el-select v-model="adaptiveForm.questionTypes" multiple collapse-tags size="small"
                     style="width: 230px" placeholder="不限题型">
            <el-option label="单选题" value="single" />
            <el-option label="多选题" value="multiple" />
            <el-option label="判断题" value="true_false" />
          </el-select>
        </div>
        <p class="config-tip">按知识点掌握度与最近发展区抽题；近期练过的原题会自动软降权。</p>
      </div>
      <template #footer>
        <el-button @click="adaptiveDialogVisible = false">取消</el-button>
        <el-button type="success" :loading="adaptiveLoading" @click="handleAdaptivePractice">
          开始练习
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onBeforeUnmount, watch } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Plus, Search, MoreFilled, MagicStick } from '@element-plus/icons-vue'
import { useNotebookStore } from '@/stores/notebook'
import QuizConfigDialog from '@/components/QuizConfigDialog.vue'
import {
  getNotes, deleteNote, getNotebooks, generateAdaptiveQuiz, getNoteTags,
  bulkDeleteNotes, bulkMoveNotes, bulkTagNotes, updateNote,
  generateQuiz, getQuizStatus, getStreamTicket
} from '@/api'

const router = useRouter()
const route = useRoute()
const store = useNotebookStore()

const notes = ref([])
const notebooks = ref([])
const loading = ref(false)
const total = ref(0)
const page = ref(1)
const pageSize = 12
const searchKeyword = ref('')
const tagFilter = ref('')
const sortBy = ref('pinned')
const tagOptions = ref([])
const adaptiveLoading = ref(false)
const adaptiveDialogVisible = ref(false)
const adaptiveForm = ref({ count: 5, scope: 'all', focus: 'balanced', questionTypes: [] })
const openAdaptiveDialog = () => {
  adaptiveForm.value = {
    count: 5,
    scope: store.currentNotebookId ? 'notebook' : 'all',
    focus: 'balanced',
    questionTypes: [],
  }
  adaptiveDialogVisible.value = true
}

const batchMode = ref(false)
const selectedIds = ref([])
const bulkWorking = ref(false)
const bulkMoveVisible = ref(false)
const bulkMoveTarget = ref(null)
const bulkTagVisible = ref(false)
const bulkTagInput = ref('')

const hasFilter = computed(() => !!(searchKeyword.value || tagFilter.value))
const allChecked = computed(() =>
  notes.value.length > 0 && notes.value.every(n => selectedIds.value.includes(n.id))
)

const formatDate = (iso) => (iso ? iso.slice(0, 16).replace('T', ' ') : '')

const fetchTags = async () => {
  try {
    const res = await getNoteTags()
    tagOptions.value = res.data.tags || []
  } catch (e) {
    console.error('获取标签失败', e)
  }
}

// 获取笔记本列表
const fetchNotebooks = async () => {
  try {
    const res = await getNotebooks()
    notebooks.value = res.data.results || res.data
  } catch (e) {
    console.error('获取笔记本失败', e)
  }
}

// 获取笔记列表
const fetchNotes = async () => {
  loading.value = true
  try {
    const params = {
      page: page.value,
      page_size: pageSize,
      ordering: sortBy.value
    }
    // 有搜索词时跨全部笔记本搜索；否则按当前所选笔记本过滤
    if (!searchKeyword.value && store.currentNotebookId) {
      params.notebook = store.currentNotebookId
    }
    if (searchKeyword.value) {
      params.search = searchKeyword.value
    }
    if (tagFilter.value) {
      params.tag = tagFilter.value
    }
    const res = await getNotes(params)
    const data = res.data
    notes.value = data.results || data
    total.value = data.count || (Array.isArray(data) ? data.length : 0)
    selectedIds.value = selectedIds.value.filter(id => notes.value.some(n => n.id === id))
  } catch (e) {
    ElMessage.error('获取笔记失败')
  } finally {
    loading.value = false
  }
}

const clearFilters = () => {
  searchKeyword.value = ''
  tagFilter.value = ''
  sortBy.value = 'pinned'
  page.value = 1
  fetchNotes()
}

const applyTagFilter = (tag) => {
  tagFilter.value = tag
  page.value = 1
  fetchNotes()
}

const handleFilterChange = () => {
  page.value = 1
  fetchNotes()
}

// ===== 列表内直接出题（不跳编辑页）=====
const generateDialogVisible = ref(false)
const generateTarget = ref(null)
const generatingQuiz = ref(false)
const progressVisible = ref(false)
const progressStage = ref('')
const progressMessage = ref('')
const progressDone = ref(0)
const progressTotal = ref(0)
const progressError = ref('')
let generateQuizId = null
let progressTimer = null
let activeSource = null

const STAGE_ACTIVE = { analyzing: 0, generating: 1, saving: 2, done: 4 }
const progressActive = computed(() => {
  const v = STAGE_ACTIVE[progressStage.value]
  return v === undefined ? 0 : v
})
const progressPercent = computed(() => {
  if (!progressTotal.value) return 0
  return Math.min(100, Math.max(0, Math.round((progressDone.value / progressTotal.value) * 100)))
})

const applyProgress = (stage, message, done, total) => {
  if (!stage) return
  progressStage.value = stage
  progressMessage.value = message || ''
  if (typeof done === 'number' && typeof total === 'number') {
    progressDone.value = done
    progressTotal.value = total
  }
}

const startGenerate = (note) => {
  generateTarget.value = note
  generateDialogVisible.value = true
}

const stopProgressTracking = () => {
  clearTimeout(progressTimer)
  progressTimer = null
  if (activeSource) {
    try { activeSource.close() } catch (e) { /* ignore */ }
    activeSource = null
  }
}

const finishProgress = () => {
  stopProgressTracking()
  generatingQuiz.value = false
}

const closeProgress = () => {
  stopProgressTracking()
  generatingQuiz.value = false
  progressVisible.value = false
  if (progressError.value) ElMessage.info('可稍后在「答题历史」中查看结果')
}

const pollQuizProgress = (quizId) => {
  const POLL_INTERVAL = 3000
  const MAX_WAIT_MS = 15 * 60 * 1000
  const startedAt = Date.now()
  const pollStatus = async () => {
    progressTimer = null
    try {
      const res = await getQuizStatus(quizId)
      const quiz = res.data
      applyProgress(quiz.progress?.stage, quiz.progress?.message,
        quiz.progress?.done, quiz.progress?.total)
      if (quiz.status === 'completed') {
        const doneText = quiz.progress?.message || `测验生成完成！共 ${quiz.question_count} 题`
        ElMessage.success(doneText)
        finishProgress()
        progressVisible.value = false
        router.push('/quiz/' + quizId)
        return
      } else if (quiz.status === 'failed') {
        progressError.value = quiz.error_message || '生成失败'
        finishProgress()
        return
      } else if (Date.now() - startedAt >= MAX_WAIT_MS) {
        progressError.value = '仍在后台生成，可稍后在「答题历史」中查看结果'
        finishProgress()
        return
      }
      progressTimer = setTimeout(pollStatus, POLL_INTERVAL)
    } catch (e) {
      if (e.response?.status === 404) {
        progressError.value = '该测验已被取消或删除'
        finishProgress()
      } else if (Date.now() - startedAt < MAX_WAIT_MS) {
        progressTimer = setTimeout(pollStatus, POLL_INTERVAL)
      } else {
        progressError.value = '检查生成状态失败，请稍后重试'
        finishProgress()
      }
    }
  }
  progressTimer = setTimeout(pollStatus, 1000)
}

const watchQuizProgress = async (quizId) => {
  stopProgressTracking()
  let ticket = ''
  try {
    const res = await getStreamTicket(quizId)
    ticket = res.data?.ticket || ''
  } catch (e) {
    pollQuizProgress(quizId)
    return
  }
  if (!ticket) {
    pollQuizProgress(quizId)
    return
  }
  const url = `/api/v1/quizzes/${quizId}/stream/?ticket=${encodeURIComponent(ticket)}`
  let es = null
  let finished = false
  const finish = () => {
    if (finished) return
    finished = true
    finishProgress()
  }
  try {
    es = new EventSource(url)
    activeSource = es
  } catch (e) {
    pollQuizProgress(quizId)
    return
  }
  es.onmessage = (event) => {
    let data
    try { data = JSON.parse(event.data) } catch (e) { return }
    const stage = data.stage
    if (stage === 'done' || stage === 'completed') {
      const doneText = data.message || '生成完成'
      applyProgress('done', doneText, data.done, data.total)
      ElMessage.success(doneText)
      finish()
      progressVisible.value = false
      router.push('/quiz/' + quizId)
    } else if (stage === 'failed') {
      progressError.value = data.message || '生成失败'
      finish()
    } else {
      applyProgress(stage, data.message, data.done, data.total)
    }
  }
  es.onerror = () => {
    if (finished) return
    finished = true
    activeSource = null
    try { es.close() } catch (e) { /* ignore */ }
    pollQuizProgress(quizId)
  }
}

const handleGenerateSubmit = async ({ count, typeCounts }) => {
  const note = generateTarget.value
  if (!note || generatingQuiz.value) return
  generateDialogVisible.value = false
  generatingQuiz.value = true
  progressVisible.value = true
  progressStage.value = ''
  progressMessage.value = '已提交生成任务，等待 Worker 处理…'
  progressDone.value = 0
  progressTotal.value = count
  progressError.value = ''
  const key = crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(16).slice(2)}`
  const types = Object.keys(typeCounts).filter(k => (typeCounts[k] || 0) > 0)
  try {
    const res = await generateQuiz(note.id, count, key, types.length ? types : ['single'], typeCounts)
    generateQuizId = res.data.quiz_id
    if (res.data.reused) {
      ElMessage.info(res.data.message || '该笔记已有生成任务，正在继续跟踪进度')
    } else {
      ElMessage.success('测验生成中，请稍候...')
    }
    watchQuizProgress(generateQuizId)
  } catch (err) {
    progressError.value = err.response?.data?.detail || err.message || '生成失败'
    generatingQuiz.value = false
  }
}

// 按配置发起自适应练习；组卷范围与策略暂存供「再练一组」沿用
const handleAdaptivePractice = async () => {
  if (adaptiveLoading.value) return
  adaptiveLoading.value = true
  const idemKey = crypto.randomUUID?.() || `${Date.now()}-${Math.random().toString(16).slice(2)}`
  try {
    const form = adaptiveForm.value
    const payload = {
      count: form.count,
      focus: form.focus,
    }
    if (form.scope === 'notebook' && store.currentNotebookId) {
      payload.notebook_id = store.currentNotebookId
    }
    if (form.questionTypes.length) payload.question_types = form.questionTypes
    const res = await generateAdaptiveQuiz(payload, idemKey)
    const practiceId = res.data.practice_quiz_id
    try {
      sessionStorage.setItem(`qf_adaptive_scope_${practiceId}`, JSON.stringify({
        count: payload.count,
        focus: res.data.focus || payload.focus,
        question_types: res.data.question_types || [],
        note_id: res.data.note_id || null,
        notebook_id: res.data.notebook_id || null,
      }))
      if (res.data.strategy || res.data.selection?.length) {
        sessionStorage.setItem(`qf_adaptive_meta_${practiceId}`, JSON.stringify({
          strategy: res.data.strategy,
          selection: res.data.selection || [],
          covered_kps: res.data.covered_kps || [],
          warnings: res.data.warnings || [],
        }))
      }
    } catch (e) { /* ignore */ }
    if (res.data.insufficient && res.data.warnings?.length) {
      ElMessage.warning(res.data.warnings[0])
    }
    adaptiveDialogVisible.value = false
    router.push('/quiz/' + practiceId)
  } catch (e) {
    ElMessage.error(e.response?.data?.detail || '自适应练习生成失败')
  } finally {
    adaptiveLoading.value = false
  }
}

// 防抖搜索
let debounceTimer = null
const debouncedFetch = () => {
  clearTimeout(debounceTimer)
  debounceTimer = setTimeout(() => {
    page.value = 1
    fetchNotes()
  }, 300)
}

// 切换笔记本
const handleNotebookChange = () => {
  page.value = 1
  fetchNotes()
}

const handleCardClick = (note) => {
  if (batchMode.value) {
    toggleSelect(note.id)
    return
  }
  router.push(`/notes/${note.id}/edit`)
}

// 批量选择
const toggleBatchMode = () => {
  batchMode.value = !batchMode.value
  selectedIds.value = []
}

const toggleSelect = (id) => {
  const idx = selectedIds.value.indexOf(id)
  if (idx >= 0) selectedIds.value.splice(idx, 1)
  else selectedIds.value.push(id)
}

const toggleAll = (checked) => {
  selectedIds.value = checked ? notes.value.map(n => n.id) : []
}

const openBulkMove = () => {
  bulkMoveTarget.value = store.currentNotebookId || notebooks.value[0]?.id || null
  bulkMoveVisible.value = true
}

const handleBulkMove = async () => {
  if (!bulkMoveTarget.value) {
    ElMessage.warning('请选择目标笔记本')
    return
  }
  bulkWorking.value = true
  try {
    const res = await bulkMoveNotes([...selectedIds.value], bulkMoveTarget.value)
    ElMessage.success(`已移动 ${res.data.updated} 篇笔记`)
    bulkMoveVisible.value = false
    selectedIds.value = []
    fetchNotes()
    fetchNotebooks()
    store.bumpNotesRevision()
  } catch (e) {
    ElMessage.error(e.response?.data?.detail || '批量移动失败')
  } finally {
    bulkWorking.value = false
  }
}

const handleBulkTag = async () => {
  const tags = bulkTagInput.value.split(/[,，]/).map(t => t.trim()).filter(Boolean)
  if (!tags.length) {
    ElMessage.warning('请输入标签')
    return
  }
  bulkWorking.value = true
  try {
    const res = await bulkTagNotes([...selectedIds.value], tags)
    ElMessage.success(`已为 ${res.data.updated} 篇笔记添加标签`)
    bulkTagVisible.value = false
    fetchNotes()
    fetchTags()
  } catch (e) {
    ElMessage.error(e.response?.data?.detail || '批量添加标签失败')
  } finally {
    bulkWorking.value = false
  }
}

const handleBulkDelete = async () => {
  try {
    await ElMessageBox.confirm(
      `确定把选中的 ${selectedIds.value.length} 篇笔记移入回收站吗？可在回收站恢复。`,
      '批量删除',
      { confirmButtonText: '移入回收站', cancelButtonText: '取消', type: 'warning' }
    )
  } catch (e) {
    return
  }
  try {
    const res = await bulkDeleteNotes([...selectedIds.value])
    ElMessage.success(`已删除 ${res.data.deleted} 篇笔记`)
    selectedIds.value = []
    fetchNotes()
    fetchTags()
    fetchNotebooks()
  } catch (e) {
    ElMessage.error(e.response?.data?.detail || '批量删除失败')
  }
}

// 笔记操作
const handleNoteCommand = async (cmd, note) => {
  if (cmd === 'pin') {
    try {
      await updateNote(note.id, { is_pinned: !note.is_pinned })
      ElMessage.success(note.is_pinned ? '已取消置顶' : '已置顶')
      fetchNotes()
    } catch (e) {
      ElMessage.error(e.response?.data?.detail || '操作失败')
    }
    return
  }
  if (cmd === 'delete') {
    try {
      await ElMessageBox.confirm(
        `删除笔记「${note.title}」后可在回收站恢复，确定删除吗？`,
        '删除确认',
        { confirmButtonText: '移入回收站', cancelButtonText: '取消', type: 'warning' }
      )
      await deleteNote(note.id)
      ElMessage.success('已移入回收站，可在「回收站」恢复')
      fetchNotes()
      fetchTags()
      fetchNotebooks()
      store.bumpNotesRevision()
    } catch (e) {
      // 用户取消删除
    }
  }
}

// 头像菜单导入成功后通过 store 版本号通知当前笔记列表刷新
watch(() => store.notesRevision, () => {
  fetchNotes()
  fetchTags()
  fetchNotebooks()
})

onMounted(() => {
  fetchNotebooks()
  fetchTags()
  fetchNotes()
})

onBeforeUnmount(stopProgressTracking)

watch(() => route.query.notebook, () => {
  store.setCurrentNotebook(Number(route.query.notebook) || null)
  page.value = 1
  fetchNotes()
}, { immediate: true })
</script>

<style scoped>
.gen-progress {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.gen-progress-title {
  margin: 0;
  font-size: 14px;
  font-weight: 600;
  color: #1d1d1f;
}

.gen-progress-hint {
  margin: 0;
  font-size: 13px;
  color: #515154;
}

.gen-progress-error {
  margin: 0;
  font-size: 13px;
  color: #f56c6c;
}

.gen-steps {
  margin-top: 8px;
}

.note-list-page {
  min-height: 100vh;
  padding: 24px;
  position: relative;
  background: #ffffff;
}

.page-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 24px;
}

.header-left h2 {
  margin: 0;
  font-size: 28px;
  font-weight: 600;
  color: #1d1d1f;
}

.user-info {
  display: flex;
  align-items: center;
  gap: 10px;
  cursor: pointer;
  padding: 8px 16px;
  border-radius: 24px;
  transition: all 0.3s ease;
  background: #1d1d1f;
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.08);
}

.user-info:hover {
  transform: translateY(-2px);
  box-shadow: 0 2px 6px rgba(0, 0, 0, 0.12);
}

.user-avatar {
  background: rgba(255, 255, 255, 0.3);
  color: #fff;
  font-weight: 600;
}

.username {
  font-size: 14px;
  color: #fff;
  font-weight: 500;
}

.dropdown-arrow {
  color: rgba(255, 255, 255, 0.9);
  font-size: 12px;
}

.toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 28px;
}

.toolbar-left {
  display: flex;
  align-items: center;
  gap: 16px;
}

.toolbar :deep(.el-select .el-input__wrapper),
.toolbar :deep(.el-input .el-input__wrapper) {
  background: #fff;
  border-radius: 24px;
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.08);
}

.toolbar :deep(.el-button) {
  background: #1d1d1f;
  border: none;
  border-radius: 24px;
  font-weight: 500;
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.08);
  transition: all 0.3s ease;
}

.toolbar :deep(.el-button:hover) {
  transform: translateY(-2px);
  box-shadow: 0 2px 6px rgba(0, 0, 0, 0.12);
}

.notes-container {
  min-height: 400px;
}

.note-card {
  cursor: pointer;
  transition: all 0.3s ease;
  border-radius: 16px;
  border: none;
  background: #fff;
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.06);
}

.note-card:hover {
  transform: translateY(-6px);
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.1);
}

.note-card-header {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  margin-bottom: 12px;
}

.note-title {
  margin: 0;
  font-size: 16px;
  font-weight: 600;
  color: #1d1d1f;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  flex: 1;
}

.more-icon {
  color: #909399;
  cursor: pointer;
  padding: 4px;
  border-radius: 4px;
  transition: all 0.2s;
}

.more-icon:hover {
  background: #f5f5f7;
  color: #1d1d1f;
}

.note-meta {
  display: flex;
  align-items: center;
  gap: 12px;
  margin: 0 0 12px;
  font-size: 12px;
  color: #909399;
}

.note-meta :deep(.el-tag) {
  background: rgba(0, 0, 0, 0.06);
  border-color: rgba(0, 0, 0, 0.1);
  color: #86868b;
}

.date {
  margin-left: auto;
}

.note-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.note-card-actions {
  display: flex;
  justify-content: flex-end;
  margin-top: 12px;
  padding-top: 8px;
  border-top: 1px dashed var(--qf-line);
}

.note-tags :deep(.el-tag) {
  background: rgba(0, 0, 0, 0.06);
  border-color: rgba(0, 0, 0, 0.1);
  color: #86868b;
}

.pagination-wrap {
  display: flex;
  justify-content: center;
  margin-top: 32px;
}

.pagination-wrap :deep(.el-pagination) {
  background: #fff;
  padding: 12px 20px;
  border-radius: 24px;
  box-shadow: 0 2px 12px rgba(0, 0, 0, 0.06);
}

:deep(.el-empty) {
  background: #fff;
  border-radius: 16px;
  padding: 40px;
  box-shadow: 0 4px 16px rgba(0, 0, 0, 0.06);
}

:deep(.el-dropdown-menu) {
  background: #fff;
  border-radius: 12px;
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.12);
}

:deep(.el-dropdown-menu__item) {
  color: #1d1d1f;
}

:deep(.el-dropdown-menu__item:hover) {
  background: rgba(0, 0, 0, 0.06);
  color: #1d1d1f;
}

/* ============ Mobile: <= 768px ============ */
@media (max-width: 768px) {
  .note-list-page {
    padding: 16px;
  }

  .page-header {
    flex-wrap: wrap;
    gap: 12px;
    margin-bottom: 16px;
  }

  .header-left h2 {
    font-size: 22px;
  }

  .toolbar {
    flex-direction: column;
    gap: 12px;
    align-items: stretch;
    margin-bottom: 20px;
  }

  .toolbar-left {
    flex-direction: column;
    width: 100%;
    gap: 12px;
  }

  .toolbar-left :deep(.el-select) {
    width: 100% !important;
  }

  .toolbar-left :deep(.el-input) {
    width: 100% !important;
    margin-left: 0 !important;
  }

  .toolbar > :deep(.el-button) {
    width: 100%;
  }

  .note-card:hover {
    transform: translateY(-3px);
  }
}
</style>

<style scoped>
/* ===== index cards ===== */
.note-list-page {
  min-height: auto;
  padding: 0;
  background: transparent;
}

.page-header {
  margin-bottom: 26px;
}

.toolbar {
  padding-bottom: 16px;
  margin-bottom: 24px;
  border-bottom: 1px dashed var(--qf-line);
}

.toolbar :deep(.el-select .el-input__wrapper),
.toolbar :deep(.el-input .el-input__wrapper) {
  border-radius: 3px;
  box-shadow: 0 0 0 1px var(--qf-line) inset;
  background: var(--qf-surface);
}

.toolbar :deep(.el-button) {
  border-radius: 3px;
  box-shadow: none;
  transform: none;
}

.toolbar :deep(.el-button:hover) {
  transform: none;
  box-shadow: none;
}

.note-card {
  position: relative;
  border: 1px solid var(--qf-line);
  border-radius: 3px;
  background: var(--qf-surface);
  box-shadow: none;
  transition: transform 0.16s ease, box-shadow 0.16s ease;
}

.note-card::before {
  content: "";
  position: absolute;
  top: -1px;
  left: 18px;
  width: 48px;
  height: 4px;
  background: var(--qf-accent);
}

.note-card:hover {
  transform: translate(-2px, -2px);
  box-shadow: 4px 4px 0 rgba(22, 33, 28, 0.14);
}

.note-card-header {
  margin-bottom: 10px;
}

.note-title {
  font-size: 17px;
  font-weight: 800;
  letter-spacing: -0.02em;
  color: var(--qf-ink);
}

.note-meta {
  font-family: var(--qf-mono);
  font-size: 10px;
  letter-spacing: 0.04em;
  color: var(--qf-muted);
}

.note-meta :deep(.el-tag),
.note-tags :deep(.el-tag) {
  background: transparent;
  border-color: var(--qf-line);
  color: var(--qf-muted);
}

.more-icon {
  color: var(--qf-muted);
}

.more-icon:hover {
  background: var(--qf-primary-soft);
  color: var(--qf-primary);
}

.pagination-wrap :deep(.el-pagination) {
  background: transparent;
  padding: 0;
  border-radius: 0;
  box-shadow: none;
}

@media (max-width: 768px) {
  .note-list-page {
    padding: 0;
  }
}

.toolbar-right {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}


.search-scope {
  margin: -12px 0 12px;
  font-size: 12px;
  color: var(--qf-muted);
}

.batch-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  padding: 10px 14px;
  margin-bottom: 16px;
  border: 1px solid var(--qf-line);
  background: var(--qf-surface);
  font-size: 13px;
}

.batch-count {
  color: var(--qf-muted);
  margin-right: auto;
}

.batch-check {
  margin-right: 6px;
}

.note-card.selected {
  border-color: var(--qf-primary);
  box-shadow: 0 0 0 2px rgba(22, 33, 28, 0.12);
}

.pin-tag {
  margin-right: 4px;
  flex-shrink: 0;
}

.note-snippet {
  margin: 0 0 10px;
  font-size: 12px;
  line-height: 1.6;
  color: var(--qf-muted);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  word-break: break-word;
}

.note-snippet :deep(mark) {
  background: #fdf3d8;
  color: #8a5a00;
  padding: 0 2px;
}

.tag-clickable {
  cursor: pointer;
}

.notes-container .el-row {
  row-gap: 0;
}

.adaptive-config .config-row {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 14px;
}

.config-label {
  width: 44px;
  flex-shrink: 0;
  font-size: 13px;
  color: #515154;
}

.config-hint {
  font-size: 12px;
  color: #86868b;
}

.config-tip {
  margin: 4px 0 0;
  font-size: 12px;
  color: #86868b;
  line-height: 1.5;
}

</style>
