<template>
  <div class="note-edit-page">
    <div class="edit-container">
      <el-button @click="$router.back()" class="back-btn">
        <el-icon><ArrowLeft /></el-icon>
        返回
      </el-button>

      <el-card class="edit-card">
        <template #header>
          <div class="card-header">
            <p class="qf-eyebrow">{{ isEdit ? '笔记 / 编辑' : '笔记 / 新建' }}</p>
            <h2>{{ isEdit ? '编辑笔记' : '创建笔记' }}</h2>
          </div>
        </template>

        <el-form :model="form" label-position="top" class="edit-form">
          <el-form-item label="标题">
            <el-input
              v-model="form.title"
              placeholder="请输入笔记标题"
              size="large"
            />
          </el-form-item>

          <el-form-item label="所属笔记本">
            <el-select v-model="form.notebook" placeholder="请选择笔记本" size="large" style="width: 100%">
              <el-option
                v-for="nb in store.notebooks"
                :key="nb.id"
                :label="nb.name"
                :value="nb.id"
              />
            </el-select>
          </el-form-item>

          <el-form-item>
            <template #label>
              内容（支持 Markdown）
              <span class="label-hint">建议不超过 3000 字</span>
            </template>
            <MarkdownEditor v-model="form.content_md" />
            <div class="content-count">共 {{ contentLength }} 字</div>
          </el-form-item>

          <el-form-item>
            <template #label>
              标签（用逗号分隔）
              <span class="label-hint">最多 10 个，单个不超过 20 字，自动去重</span>
            </template>
            <el-input
              v-model="tagInput"
              size="large"
              placeholder="用逗号分隔，如：Python, Django, 后端"
            />
          </el-form-item>

          <div v-if="isEdit" class="quiz-action">
            <el-button type="warning" :disabled="generating" @click="showQuizCountDialog = true" size="large">
              <el-icon v-if="generating" class="qf-spin"><Loading /></el-icon>
              <el-icon v-else><MagicStick /></el-icon>
              {{ generating ? '生成中…' : '生成测验' }}
            </el-button>
          </div>

          <el-card v-if="generating" class="quiz-progress" shadow="never">
            <div class="progress-head">
              <span class="progress-title">出题进行中</span>
              <span class="progress-hint">{{ progressMessage || '已提交任务，等待处理…' }}</span>
            </div>
            <el-steps :active="progressActive" finish-status="success" align-center>
              <el-step title="抽取知识点" description="解析笔记中的知识点" />
              <el-step title="生成题目" description="分块并发调用大模型" />
              <el-step title="保存题目" description="结构校验与质量门控" />
              <el-step title="完成" description="即将进入答题" />
            </el-steps>
            <el-progress
              v-if="progressTotal > 0"
              class="progress-bar"
              :percentage="progressPercent"
              :stroke-width="6"
              :show-text="false"
            />
          </el-card>

          <div class="save-status" :class="{ dirty }">
            {{ saveStatusText }}
          </div>

          <div class="form-actions">
            <el-button type="primary" @click="handleSave" :loading="saving" size="large" class="save-btn">
              {{ isEdit ? '保存修改' : '创建笔记' }}
            </el-button>
            <el-button v-if="isEdit" @click="openVersions" size="large">
              历史版本
            </el-button>
            <el-button v-if="isEdit" type="danger" @click="handleDelete" :loading="deleting" size="large">
              删除笔记
            </el-button>
          </div>
        </el-form>
      </el-card>
    </div>

    <!-- 题目数量与题型分配对话框（与笔记列表页共用） -->
    <QuizConfigDialog
      v-model="showQuizCountDialog"
      :initial-count="quizCountToGenerate"
      :initial-counts="quizTypeCountsToGenerate"
      @submit="handleQuizConfigSubmit"
    />

    <!-- 历史版本对话框 -->
    <el-dialog v-model="versionsVisible" title="历史版本" width="560px">
      <div v-loading="versionsLoading" class="versions-body">
        <el-empty v-if="!versionsLoading && versions.length === 0" description="还没有历史版本，保存修改后会自动生成" />
        <div v-for="v in versions" :key="v.id" class="version-row">
          <div class="version-info">
            <strong>{{ v.title || '（无标题）' }}</strong>
            <span>{{ formatTime(v.created_at) }} · {{ (v.content_md || '').length }} 字</span>
          </div>
          <el-button size="small" :loading="restoringVersionId === v.id" @click="handleRestoreVersion(v)">
            恢复此版本
          </el-button>
        </div>
      </div>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted, onBeforeUnmount, watch } from 'vue'
import { useRoute, useRouter, onBeforeRouteLeave } from 'vue-router'
import { useNotebookStore } from '@/stores/notebook'
import { createNote, getNoteDetail, updateNote, deleteNote, generateQuiz, getQuizStatus, getStreamTicket, getNoteVersions, restoreNoteVersion, getQuizHistory } from '@/api'
import { ElMessage, ElMessageBox } from 'element-plus'
import { ArrowLeft, MagicStick, Loading } from '@element-plus/icons-vue'
import MarkdownEditor from '@/components/MarkdownEditor.vue'
import QuizConfigDialog from '@/components/QuizConfigDialog.vue'

const route = useRoute()
const router = useRouter()
const store = useNotebookStore()

const isEdit = !!route.params.id

const form = reactive({
  title: '',
  notebook: store.currentNotebookId || null,
  content_md: ''
})
const tagInput = ref('')
const saving = ref(false)
const deleting = ref(false)
const generating = ref(false)
const currentQuizId = ref(null)
const contentLength = ref(0)
const showQuizCountDialog = ref(false)
const loaded = ref(false)
const initialSnapshot = ref('')
const escapeLeave = ref(false)
const draftSavedAt = ref('')
const versionsVisible = ref(false)
const versions = ref([])
const versionsLoading = ref(false)
const restoringVersionId = ref(null)
let draftTimer = null
const quizCountToGenerate = ref(5)
const quizTypeCountsToGenerate = ref({ single: 5, multiple: 0, true_false: 0 })
// 出题进度：阶段来自后端 SSE 推送（analyzing / generating / saving / done）
const progressStage = ref('')
const progressMessage = ref('')
const progressDone = ref(0)
const progressTotal = ref(0)
const STAGE_TEXT = {
  analyzing: '正在抽取知识点',
  generating: '正在生成题目（分块并发调用大模型）',
  saving: '正在校验并保存题目',
  done: '生成完成'
}
const STAGE_ACTIVE = { analyzing: 0, generating: 1, saving: 2, done: 4 }
const progressActive = computed(() => {
  const v = STAGE_ACTIVE[progressStage.value]
  return v === undefined ? 0 : v
})
const applyProgress = (stage, message, done, total) => {
  if (!stage) return
  progressStage.value = stage
  progressMessage.value = message || STAGE_TEXT[stage] || ''
  if (typeof done === 'number' && typeof total === 'number') {
    progressDone.value = done
    progressTotal.value = total
  }
}
const progressPercent = computed(() => {
  if (!progressTotal.value) return 0
  return Math.min(100, Math.max(0, Math.round((progressDone.value / progressTotal.value) * 100)))
})
let idempotencyKey = ''          // 本次"生成测验"意图的唯一编号（幂等键）
let progressTimer = null
let activeSource = null

const newIdempotencyKey = () =>
  (crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(16).slice(2)}`)

const handleQuizConfigSubmit = ({ count, typeCounts }) => {
  quizCountToGenerate.value = count
  quizTypeCountsToGenerate.value = typeCounts
  // 每次点击"开始生成"生成一个新的幂等键：
  // 同一次点击产生的重复/重试请求，后端只会创建一个测验。
  idempotencyKey = newIdempotencyKey()
  showQuizCountDialog.value = false
  doGenerateQuiz()
}

const updateContentLength = () => {
  contentLength.value = (form.content_md || '').length
}

watch(() => form.content_md, updateContentLength)

const tagsArray = () =>
  tagInput.value.split(/[,，]/).map(t => t.trim()).filter(Boolean)

const snapshotOf = () => JSON.stringify({
  title: form.title,
  notebook: form.notebook,
  content_md: form.content_md,
  tags: tagsArray()
})

const dirty = computed(() => loaded.value && snapshotOf() !== initialSnapshot.value)
const draftKey = computed(() => `qf_note_draft_${route.params.id || 'new'}`)
const saveStatusText = computed(() => {
  if (dirty.value) {
    return draftSavedAt.value
      ? `有未保存的修改 · 草稿已自动保存 ${draftSavedAt.value}`
      : '有未保存的修改'
  }
  return isEdit ? '当前内容与已保存版本一致' : '尚未填写内容'
})

const clearDraft = () => {
  try { localStorage.removeItem(draftKey.value) } catch (e) { /* ignore */ }
  draftSavedAt.value = ''
}

const scheduleDraftSave = () => {
  clearTimeout(draftTimer)
  draftTimer = setTimeout(() => {
    if (!loaded.value) return
    if (!dirty.value) {
      clearDraft()
      return
    }
    try {
      localStorage.setItem(draftKey.value, JSON.stringify({
        data: { title: form.title, notebook: form.notebook, content_md: form.content_md, tags: tagInput.value },
        savedAt: Date.now()
      }))
      draftSavedAt.value = new Date().toLocaleTimeString('zh-CN', { hour12: false }).slice(0, 5)
    } catch (e) { /* 存储不可用时忽略 */ }
  }, 700)
}

watch([() => form.title, () => form.notebook, () => form.content_md, tagInput], () => {
  if (loaded.value) scheduleDraftSave()
})

const confirmLeave = async () => {
  if (escapeLeave.value || !dirty.value) return true
  try {
    await ElMessageBox.confirm('当前修改尚未保存，确定离开吗？', '未保存提示', {
      confirmButtonText: '离开', cancelButtonText: '继续编辑', type: 'warning'
    })
    return true
  } catch (e) {
    return false
  }
}

onBeforeRouteLeave(async () => {
  if (escapeLeave.value || !dirty.value) return true
  return await confirmLeave()
})

const beforeUnloadHandler = (e) => {
  if (!dirty.value || escapeLeave.value) return
  e.preventDefault()
  e.returnValue = ''
}

const tryRestoreDraft = async () => {
  let draft = null
  try {
    draft = JSON.parse(localStorage.getItem(draftKey.value) || 'null')
  } catch (e) { draft = null }
  if (!draft || !draft.data) return
  if (JSON.stringify(draft.data) === snapshotOf()) {
    clearDraft()
    return
  }
  try {
    await ElMessageBox.confirm(
      `检测到 ${new Date(draft.savedAt || Date.now()).toLocaleString('zh-CN', { hour12: false })} 自动保存的未提交草稿，是否恢复？`,
      '恢复草稿',
      { confirmButtonText: '恢复草稿', cancelButtonText: '丢弃', type: 'info' }
    )
    form.title = draft.data.title || ''
    form.notebook = draft.data.notebook || form.notebook
    form.content_md = draft.data.content_md || ''
    tagInput.value = draft.data.tags || ''
    draftSavedAt.value = new Date(draft.savedAt || Date.now()).toLocaleTimeString('zh-CN', { hour12: false }).slice(0, 5)
  } catch (e) {
    clearDraft()
  }
}

onMounted(async () => {
  window.addEventListener('beforeunload', beforeUnloadHandler)
  await store.fetchNotebooks()

  if (isEdit) {
    try {
      const res = await getNoteDetail(route.params.id)
      form.title = res.data.title
      form.notebook = res.data.notebook
      form.content_md = res.data.content_md
      tagInput.value = (res.data.tags || []).join(', ')
    } catch {
      ElMessage.error('笔记不存在')
      escapeLeave.value = true
      router.push('/')
      return
    }
  }

  updateContentLength()
  initialSnapshot.value = snapshotOf()
  loaded.value = true
  await tryRestoreDraft()

  // 恢复进行中的出题任务：刷新页面 / 重新进入编辑页后继续跟踪进度
  if (isEdit) {
    try {
      const hist = await getQuizHistory()
      const active = (hist.data || []).find(
        q => q.note_id === Number(route.params.id) && q.status === 'processing'
      )
      if (active) {
        generating.value = true
        currentQuizId.value = active.id
        applyProgress(active.progress?.stage || 'analyzing', active.progress?.message,
          active.progress?.done, active.progress?.total)
        watchQuizProgress(active.id)
      }
    } catch (e) { /* 恢复失败不打扰用户 */ }
  }

  // 从笔记列表的「生成测验」快捷入口进入时，直接弹出题量选择
  if (isEdit && route.query.generate === '1' && !generating.value) {
    showQuizCountDialog.value = true
  }
})

onBeforeUnmount(() => {
  window.removeEventListener('beforeunload', beforeUnloadHandler)
  clearTimeout(draftTimer)
  stopProgressTracking()
})

const handleSave = async () => {
  if (!form.title.trim() || !(form.content_md || '').trim()) {
    ElMessage.warning('标题和内容不能为空')
    return
  }
  saving.value = true
  try {
    const data = {
      title: form.title,
      notebook: form.notebook,
      content_md: form.content_md,
      tags: tagsArray()
    }
    if (isEdit) {
      await updateNote(route.params.id, data)
      ElMessage.success('笔记已保存')
    } else {
      await createNote(data)
      ElMessage.success('笔记已创建')
    }
    initialSnapshot.value = snapshotOf()
    escapeLeave.value = true
    clearDraft()
    store.bumpNotesRevision()
    router.push('/notes')
  } catch (err) {
    const detail = err.response?.data?.detail
    const first = err.response?.data && typeof err.response.data === 'object'
      ? Object.values(err.response.data).flat()[0]
      : null
    ElMessage.error(detail || (typeof first === 'string' ? first : '保存失败'))
  } finally {
    saving.value = false
  }
}

const handleDelete = async () => {
  try {
    await ElMessageBox.confirm('确定删除这篇笔记吗？', '警告', { type: 'warning' })
    deleting.value = true
    await deleteNote(route.params.id)
    ElMessage.success('笔记已删除')
    escapeLeave.value = true
    clearDraft()
    store.bumpNotesRevision()
    router.push('/notes')
  } catch (e) {
    // 用户取消删除
  } finally {
    deleting.value = false
  }
}

const formatTime = (iso) => {
  if (!iso) return ''
  return new Date(iso).toLocaleString('zh-CN', { hour12: false })
}

const openVersions = async () => {
  versionsVisible.value = true
  versionsLoading.value = true
  try {
    const res = await getNoteVersions(route.params.id)
    versions.value = res.data.versions || []
  } catch (e) {
    ElMessage.error(e.response?.data?.detail || '获取历史版本失败')
    versions.value = []
  } finally {
    versionsLoading.value = false
  }
}

const handleRestoreVersion = async (v) => {
  try {
    await ElMessageBox.confirm(
      `恢复到 ${formatTime(v.created_at)} 的版本？当前内容会先自动存为一条历史版本。`,
      '恢复历史版本',
      { confirmButtonText: '恢复', cancelButtonText: '取消', type: 'warning' }
    )
  } catch (e) {
    return
  }
  restoringVersionId.value = v.id
  try {
    const res = await restoreNoteVersion(route.params.id, v.id)
    const note = res.data.note
    form.title = note.title
    form.notebook = note.notebook
    form.content_md = note.content_md
    tagInput.value = (note.tags || []).join(', ')
    initialSnapshot.value = snapshotOf()
    clearDraft()
    versionsVisible.value = false
    store.bumpNotesRevision()
    ElMessage.success('已恢复到该版本')
  } catch (e) {
    ElMessage.error(e.response?.data?.detail || '恢复失败')
  } finally {
    restoringVersionId.value = null
  }
}

const stopProgressTracking = () => {
  clearTimeout(progressTimer)
  progressTimer = null
  if (activeSource) {
    try { activeSource.close() } catch (e) { /* ignore */ }
    activeSource = null
  }
}

const finishGenerating = () => {
  stopProgressTracking()
  generating.value = false
  progressStage.value = ''
  progressMessage.value = ''
}

const pollQuizProgress = (quizId) => {
  // 兜底轮询：按「总等待时长」判定超时，而不是固定 2 分钟（长笔记加重试很容易超过）
  const POLL_INTERVAL = 3000
  const MAX_WAIT_MS = 15 * 60 * 1000
  const startedAt = Date.now()
  const pollStatus = async () => {
    progressTimer = null
    try {
      const statusRes = await getQuizStatus(quizId)
      const quiz = statusRes.data
      // 轮询兜底也驱动进度卡片（后端 progress 字段含 stage/done/total/message）
      applyProgress(quiz.progress?.stage, quiz.progress?.message,
        quiz.progress?.done, quiz.progress?.total)

      if (quiz.status === 'completed') {
        const doneText = quiz.progress?.message || `测验生成完成！共 ${quiz.question_count} 题，正在跳转...`
        ElMessage.success(doneText)
        finishGenerating()
        router.push('/quiz/' + quizId)
          .catch(err => ElMessage.error('跳转失败：' + (err.message || '路由错误')))
        return
      } else if (quiz.status === 'failed') {
        ElMessage.error('测验生成失败：' + (quiz.error_message || '未知错误'))
      } else if (Date.now() - startedAt >= MAX_WAIT_MS) {
        // 任务仍在后台运行：停止本次轮询，不误报失败，稍后可在答题历史查看
        ElMessage.warning('生成仍在后台进行，可稍后在「答题历史」中查看结果')
      } else {
        progressTimer = setTimeout(pollStatus, POLL_INTERVAL)
        return
      }
    } catch (e) {
      if (e.response?.status === 404) {
        ElMessage.error('该测验已被取消或删除')
      } else if (Date.now() - startedAt < MAX_WAIT_MS) {
        // 网络错误：重试而不是直接停止（避免 Celery 慢导致失败）
        progressTimer = setTimeout(pollStatus, POLL_INTERVAL)
        return
      } else {
        ElMessage.error('检查生成状态失败:' + (e.response?.data?.detail || e.message || '网络错误'))
      }
    }
    finishGenerating()
  }
  progressTimer = setTimeout(pollStatus, 1000)
}

const watchQuizProgress = async (quizId) => {
  stopProgressTracking()
  // 先用认证请求换取一次性短时票据，URL 中不出现 JWT
  let ticket = ''
  try {
    const res = await getStreamTicket(quizId)
    ticket = res.data?.ticket || ''
  } catch (e) {
    // 票据获取失败时直接回退到轮询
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
    finishGenerating()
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
      progressMessage.value = `${doneText}，正在跳转…`
      ElMessage.success(doneText)
      finish()
      router.push('/quiz/' + quizId).catch(err => ElMessage.error('跳转失败：' + (err.message || '路由错误')))
    } else if (stage === 'failed') {
      ElMessage.error('测验生成失败：' + (data.message || '未知错误'))
      finish()
    } else {
      // analyzing / generating / saving：驱动进度卡片
      applyProgress(stage, data.message, data.done, data.total)
    }
  }

  es.onerror = () => {
    // SSE 异常时回退到轮询，保证功能可用
    if (finished) return
    finished = true
    activeSource = null
    try { es.close() } catch (e) { /* ignore */ }
    pollQuizProgress(quizId)
  }
}

const doGenerateQuiz = async () => {
  try{
    generating.value = true
    applyProgress('analyzing', '已提交生成任务，等待 Worker 处理…')
    const typeCounts = quizTypeCountsToGenerate.value || { single: quizCountToGenerate.value }
    const types = Object.keys(typeCounts).filter(k => (typeCounts[k] || 0) > 0)
    const res = await generateQuiz(
      route.params.id, quizCountToGenerate.value, idempotencyKey,
      types.length ? types : ['single'], typeCounts
    )
    currentQuizId.value = res.data.quiz_id

    if (res.data.reused) {
      ElMessage.info(res.data.message || '该笔记已有生成任务，正在继续跟踪进度')
    } else {
      ElMessage.success('测验生成中，请稍候...')
    }
    watchQuizProgress(currentQuizId.value)
  } catch (err) {
    ElMessage.error('生成测验失败:'+(err.response?.data?.detail || err.message || '网络错误'))
    generating.value = false
  }
}
</script>

<style scoped>
.note-edit-page {
  min-height: 100vh;
  padding: 24px;
  position: relative;
  background: #f5f5f7;
}

.edit-container {
  max-width: 900px;
  margin: 0 auto;
}

.back-btn {
  background: #1d1d1f;
  border: none;
  color: #fff;
  border-radius: 24px;
  margin-bottom: 20px;
  transition: all 0.3s ease;
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.08);
}

.back-btn:hover {
  transform: translateX(-4px);
  box-shadow: 0 2px 6px rgba(0, 0, 0, 0.12);
}

.edit-card {
  border-radius: 20px;
  background: #fff;
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.06);
  border: none;
}

.edit-card :deep(.el-card__header) {
  border-bottom: 1px solid #f0f0f0;
  padding: 20px 24px;
}

.edit-card :deep(.el-card__body) {
  padding: 24px;
}

.card-header h2 {
  margin: 0;
  font-size: 24px;
  font-weight: 600;
  color: #1d1d1f;
}

.edit-form :deep(.el-form-item__label) {
  font-weight: 600;
  color: #1d1d1f;
  font-size: 15px;
}

.edit-form :deep(.el-input__wrapper),
.edit-form :deep(.el-select .el-input__wrapper) {
  border-radius: 12px;
  padding: 4px 16px;
  background: #f5f5f7;
  box-shadow: none;
  border: 1px solid #e0e0e0;
  transition: all 0.3s ease;
}

.edit-form :deep(.el-input__wrapper:hover),
.edit-form :deep(.el-select .el-input__wrapper:hover) {
  border-color: #1d1d1f;
}

.edit-form :deep(.el-input__wrapper.is-focus),
.edit-form :deep(.el-select .el-input__wrapper.is-focus) {
  border-color: #1d1d1f;
  box-shadow: 0 0 0 3px rgba(0, 0, 0, 0.1);
}

.editor-wrapper {
  border-radius: 12px;
  overflow: hidden;
  border: 1px solid #e0e0e0;
}

.label-hint {
  font-size: 12px;
  font-weight: 400;
  color: #86868b;
  margin-left: 8px;
}

.content-count {
  margin-top: 8px;
  font-size: 13px;
  color: #86868b;
  text-align: right;
}

.quiz-action {
  margin-bottom: 24px;
}

.quiz-progress {
  margin-bottom: 24px;
  border-radius: 16px;
  border: 1px solid #e8f1ee;
  background: #f7fbf9;
}

.quiz-progress :deep(.el-card__body) {
  padding: 18px 20px 8px;
}

.progress-head {
  display: flex;
  align-items: baseline;
  gap: 12px;
  margin-bottom: 16px;
}

.progress-bar {
  margin: 4px 0 12px;
}

.progress-title {
  font-weight: 600;
  color: #14584a;
}

.progress-hint {
  font-size: 13px;
  color: #6b7a76;
}

.quiz-action :deep(.el-button--warning) {
  background: #e6a23c;
  border: none;
  border-radius: 24px;
  font-weight: 600;
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.08);
  transition: all 0.3s ease;
}

.quiz-action :deep(.el-button--warning:hover) {
  transform: translateY(-2px);
  box-shadow: 0 2px 6px rgba(0, 0, 0, 0.12);
}

.save-status {
  margin-top: 16px;
  font-size: 12px;
  color: #86868b;
}

.save-status.dirty {
  color: #b88230;
}

.versions-body {
  max-height: 420px;
  overflow-y: auto;
  min-height: 120px;
}

.version-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 0;
  border-bottom: 1px dashed #eee;
}

.version-info {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}

.version-info strong {
  font-size: 14px;
  color: #1d1d1f;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.version-info span {
  font-size: 12px;
  color: #86868b;
}

.form-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 16px;
  margin-top: 24px;
}

.save-btn {
  background: #1d1d1f;
  border: none;
  border-radius: 24px;
  font-weight: 600;
  font-size: 16px;
  padding: 12px 32px;
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.08);
  transition: all 0.3s ease;
}

.save-btn:hover:not(:disabled) {
  transform: translateY(-2px);
  box-shadow: 0 2px 6px rgba(0, 0, 0, 0.12);
}

.save-btn:disabled {
  opacity: 0.7;
}

.form-actions :deep(.el-button--danger) {
  background: #f56c6c;
  border: none;
  border-radius: 24px;
  font-weight: 500;
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.08);
  transition: all 0.3s ease;
}

.form-actions :deep(.el-button--danger:hover) {
  transform: translateY(-2px);
  box-shadow: 0 2px 6px rgba(0, 0, 0, 0.12);
}

/* ============ Mobile: <= 768px ============ */
@media (max-width: 768px) {
  .note-edit-page {
    padding: 12px;
  }

  .edit-container {
    max-width: 100%;
  }

  .edit-card :deep(.el-card__header) {
    padding: 16px;
  }

  .edit-card :deep(.el-card__body) {
    padding: 16px;
  }

  .card-header h2 {
    font-size: 20px;
  }

  .editor-wrapper :deep(.toastui-editor-defaultUI) {
    height: 350px !important;
  }

  .form-actions {
    flex-direction: column;
    gap: 12px;
  }

  .save-btn {
    width: 100%;
    padding: 12px 20px;
  }

  .form-actions :deep(.el-button--danger) {
    width: 100%;
  }

  .back-btn {
    margin-bottom: 12px;
  }
}
</style>

<style scoped>
/* ===== note sheet ===== */
.note-edit-page {
  padding: 0;
  background: transparent;
}

.back-btn {
  background: transparent;
  border: 1px solid var(--qf-line);
  color: var(--qf-ink-soft);
  border-radius: 3px;
  box-shadow: none;
}

.back-btn:hover {
  transform: none;
  background: var(--qf-surface);
  border-color: var(--qf-primary);
  color: var(--qf-primary);
  box-shadow: none;
}

.edit-card {
  position: relative;
  border: 1px solid var(--qf-line);
  border-radius: 3px;
  box-shadow: none;
}

.edit-card::before {
  content: "";
  position: absolute;
  top: -1px;
  left: 22px;
  width: 56px;
  height: 4px;
  background: var(--qf-accent);
}

.edit-card :deep(.el-card__header) {
  border-bottom: 1px solid var(--qf-line);
  padding: 22px 26px;
}

.edit-card :deep(.el-card__body) {
  padding: 26px;
}

.card-header h2 {
  font-size: 30px;
  font-weight: 800;
  letter-spacing: -0.03em;
}

.edit-form :deep(.el-form-item__label) {
  font-family: var(--qf-mono);
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.08em;
  color: var(--qf-muted);
}

.edit-form :deep(.el-input__wrapper),
.edit-form :deep(.el-select .el-input__wrapper) {
  border-radius: 3px;
  padding: 4px 12px;
  background: var(--qf-surface);
  box-shadow: 0 0 0 1px var(--qf-line) inset;
  border: none;
}

.edit-form :deep(.el-input__wrapper.is-focus),
.edit-form :deep(.el-select .el-input__wrapper.is-focus) {
  box-shadow: 0 0 0 1px var(--qf-primary) inset;
}

.editor-wrapper {
  border: 1px solid var(--qf-line);
  border-radius: 3px;
}

.quiz-action :deep(.el-button--warning) {
  border-radius: 3px;
  font-weight: 700;
  box-shadow: none;
}

.quiz-action :deep(.el-button--warning:hover) {
  transform: none;
  box-shadow: none;
}

.save-btn {
  border-radius: 3px;
  box-shadow: none;
}

.save-btn:hover:not(:disabled) {
  transform: none;
  box-shadow: none;
}

.form-actions :deep(.el-button--danger) {
  border-radius: 3px;
  box-shadow: none;
}

.form-actions :deep(.el-button--danger:hover) {
  transform: none;
  box-shadow: none;
}

.qf-spin {
  animation: qf-spin 0.9s linear infinite;
}

@keyframes qf-spin {
  to {
    transform: rotate(360deg);
  }
}
</style>