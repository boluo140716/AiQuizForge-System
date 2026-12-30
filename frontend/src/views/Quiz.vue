<template>
  <div class="quiz-page">
    <!-- 顶部导航 -->
    <div class="page-header">
      <el-button text @click="$router.back()">
        <el-icon><ArrowLeft /></el-icon>
        返回
      </el-button>
      <div>
        <p class="qf-eyebrow">测验 / 答题</p>
        <h2>测验答题</h2>
      </div>
      <div class="quiz-info">
        <span v-if="!submitted && questions.length > 0" class="score-rule">
          共 {{ questions.length }} 题 · 每题 1 分
        </span>
        <el-button v-if="!submitted && questions.length > 0" size="small" @click="openManage">
          管理题目
        </el-button>
        <el-tag type="info">第 {{ currentIndex + 1 }} / {{ questions.length }} 题</el-tag>
      </div>
    </div>

    <!-- 加载状态 -->
    <div v-if="loading" class="loading-wrap">
      <el-skeleton :rows="6" animated />
    </div>

    <!-- 答题卡片 -->
    <div v-else-if="!submitted && questions.length > 0" class="quiz-content">
      <el-collapse v-if="adaptiveMeta.selection?.length" class="adaptive-basis">
        <el-collapse-item name="basis">
          <template #title>
            <span>本次组卷依据 · {{ adaptiveMeta.strategy?.focus_label || '综合均衡' }}（{{ adaptiveMeta.selection.length }} 题）</span>
          </template>
          <div v-if="adaptiveMeta.covered_kps?.length" class="basis-covered">
            <span class="basis-covered-title">覆盖知识点：</span>
            <span v-for="kp in adaptiveMeta.covered_kps" :key="kp.kp_id" class="basis-kp">
              {{ kp.kp_name }}：{{ (kp.mastery * 100).toFixed(0) }}%{{ kp.observed ? '' : '（冷启动）' }}
            </span>
          </div>
          <div v-for="item in adaptiveMeta.selection" :key="item.question_id" class="basis-item">
            <div class="basis-line">
              <span class="basis-stem">{{ item.stem }}</span>
              <span class="basis-score">选题分 {{ item.score }}</span>
              <el-tag v-for="reason in item.reasons" :key="reason" size="small" type="info" effect="plain">
                {{ reason }}
              </el-tag>
            </div>
            <div class="basis-kps">
              <span v-for="kp in item.kp_details" :key="kp.kp_id" class="basis-kp">
                {{ kp.kp_name }}：{{ (kp.mastery * 100).toFixed(0) }}%{{ kp.observed ? '' : '（冷启动）' }}
              </span>
            </div>
          </div>
        </el-collapse-item>
      </el-collapse>
      <el-card class="question-card">
        <div class="question-header">
          <el-tag type="warning" size="small">{{ typeLabel(currentQuestion.question_type) }}</el-tag>
          <span v-if="currentQuestion.question_type === 'multiple'" class="question-hint">
            可多选，全部选对得 1 分，漏选或错选不得分
          </span>
          <span class="question-id">#{{ currentIndex + 1 }}</span>
        </div>
        <h3 class="question-stem">{{ currentQuestion.stem }}</h3>
        <div class="options-list">
          <div
            v-for="(option, idx) in currentQuestion.options"
            :key="idx"
            :class="['option-item', { selected: includesLetter(selectedAnswers[currentQuestion.id], optionLetters[idx]) }]"
            @click="selectAnswer(currentQuestion.id, optionLetters[idx])"
          >
            <div class="option-badge">{{ optionLetters[idx] }}</div>
            <span class="option-text">{{ option }}</span>
          </div>
        </div>
      </el-card>

      <!-- 导航按钮 -->
      <div class="navigation">
        <el-button
          :disabled="currentIndex === 0"
          @click="prevQuestion"
        >
          <el-icon><ArrowLeft /></el-icon>
          上一题
        </el-button>
        <div class="page-dots">
          <span
            v-for="(_, idx) in questions"
            :key="idx"
            :class="['dot', { active: idx === currentIndex, answered: answeredQuestions.has(idx) }]"
            @click="goToQuestion(idx)"
          />
        </div>
        <el-button
          v-if="currentIndex < questions.length - 1"
          type="primary"
          @click="nextQuestion"
        >
          下一题
          <el-icon><ArrowRight /></el-icon>
        </el-button>
        <el-button
          v-else
          type="success"
          :loading="submitting"
          @click="submitQuiz"
        >
          提交答案
        </el-button>
      </div>
    </div>

    <!-- 空状态（题目加载完成但没有题目） -->
    <div v-else-if="showEmptyState" class="empty-wrap">
      <el-empty description="没有可作答的题目，请返回重试">
        <el-button type="primary" @click="router.back()">返回</el-button>
      </el-empty>
    </div>

    <!-- 提交中 -->
    <div v-else-if="submitting" class="submitting-wrap">
      <el-icon class="is-loading"><Loading /></el-icon>
      <p>正在提交答案...</p>
    </div>

    <!-- 答题结果 -->
    <div v-else-if="submitted && result" class="result-content">
      <el-card class="result-card">
        <div class="result-header">
          <div class="score-circle" :class="scoreClass">
            <span class="score-value">{{ result.score }}</span>
            <span class="score-total">/ {{ result.total }}</span>
          </div>
          <div class="result-info">
            <h3>答题完成！</h3>
            <p class="correct-rate">
              正确率：{{ (result.correct_rate * 100).toFixed(1) }}%
              <span v-if="result.duration_seconds" class="duration-text"> · 用时 {{ formatDuration(result.duration_seconds) }}</span>
            </p>
            <p v-if="result.breakdown && result.breakdown.partial_score > result.score" class="partial-tip">
              多选漏选参考部分得分：{{ result.breakdown.partial_score }}（主分与知识追踪仍按严格全对计）
            </p>
          </div>
        </div>

        <div v-if="result.breakdown && result.breakdown.by_type" class="breakdown-panel">
          <div class="breakdown-title">分项统计</div>
          <div class="breakdown-row">
            <span v-for="(stat, type) in result.breakdown.by_type" :key="type" class="breakdown-chip">
              {{ typeLabel(type) }} {{ stat.correct }}/{{ stat.total }} 正确
              <template v-if="stat.partial_score > stat.score"> · 参考部分得分 {{ stat.partial_score }}</template>
            </span>
          </div>
          <div v-if="Object.keys(result.breakdown.error_types || {}).length" class="breakdown-row">
            <span class="breakdown-title">错因分布</span>
            <span v-for="(count, err) in result.breakdown.error_types" :key="err" class="breakdown-chip">
              {{ errorLabel(err) }} × {{ count }}
            </span>
          </div>
        </div>

        <div v-if="result.mastery_changes && result.mastery_changes.length" class="breakdown-panel">
          <div class="breakdown-title">本次知识点掌握度变化</div>
          <div class="breakdown-row">
            <span v-for="m in result.mastery_changes" :key="m.kp_id" class="breakdown-chip">
              {{ m.kp_name || ('知识点 ' + m.kp_id) }}：{{ (m.before * 100).toFixed(1) }}% → {{ (m.after * 100).toFixed(1) }}%
              <strong :class="m.delta >= 0 ? 'delta-up' : 'delta-down'">（{{ deltaLabel(m.delta) }}）</strong>
            </span>
          </div>
        </div>

        <el-divider />

        <!-- 答题详情 -->
        <div class="answers-review">
          <h4>答题详情</h4>
          <div
            v-for="(item, idx) in result.answers_detail"
            :key="idx"
            :class="['review-item', { correct: item.is_right, wrong: !item.is_right }]"
          >
            <div class="review-header">
              <el-tag :type="item.is_right ? 'success' : 'danger'" size="small">
                {{ item.is_right ? '正确' : '错误' }}
              </el-tag>
              <el-tag v-if="!item.is_right && item.error_type" type="info" size="small">
                {{ errorLabel(item.error_type) }}
              </el-tag>
              <span class="review-num">第 {{ idx + 1 }} 题</span>
            </div>
            <p class="review-stem">{{ item.stem }}</p>
            <div class="review-options">
              <div v-for="(opt, oi) in item.options" :key="oi" class="review-option"
                :class="{
                  correct: includesLetter(item.correct, optionLetters[oi]),
                  wrong: includesLetter(item.selected, optionLetters[oi]) && !item.is_right
                }"
              >
                {{ optionLetters[oi] }}. {{ opt }}
                <el-icon v-if="includesLetter(item.correct, optionLetters[oi])"><Check /></el-icon>
                <el-icon v-else-if="includesLetter(item.selected, optionLetters[oi]) && !item.is_right"><Close /></el-icon>
              </div>
            </div>
            <div class="answer-compare">
              <span>你的答案：<strong :class="item.is_right ? 'text-success' : 'text-danger'">{{ item.selected || '未作答' }}</strong></span>
              <span>正确答案：<strong class="text-success">{{ item.correct }}</strong></span>
            </div>
            <div v-if="item.explanation" class="review-explanation">
              <el-icon><InfoFilled /></el-icon>
              解析：{{ item.explanation }}
            </div>
          </div>
        </div>

        <div class="result-actions">
          <el-button @click="$router.push('/')">返回首页</el-button>
          <el-button :loading="retrying" @click="retrySameQuiz">重做本卷</el-button>
          <el-button type="primary" :loading="retrying" @click="retryAdaptive">再练一组</el-button>
        </div>
      </el-card>
    </div>

    <!-- 题目管理：修正 AI 出题错误或删除单题 -->
    <el-dialog v-model="manageVisible" title="管理题目" width="720px">
      <div v-loading="manageLoading" class="manage-body">
        <el-empty v-if="!manageLoading && manageQuestions.length === 0" description="暂无题目" />
        <div v-for="(q, idx) in manageQuestions" :key="q.id" class="manage-item">
          <div class="manage-main">
            <div class="manage-meta">
              <el-tag size="small" type="warning">{{ typeLabel(q.question_type) }}</el-tag>
              <span class="manage-idx">第 {{ idx + 1 }} 题</span>
            </div>
            <p class="manage-stem">{{ q.stem }}</p>
            <p class="manage-answer">
              答案：{{ q.answer }}
              <span v-if="q.explanation" class="manage-explanation">解析：{{ q.explanation }}</span>
            </p>
          </div>
          <div class="manage-actions">
            <el-button size="small" @click="openEditQuestion(q)">编辑</el-button>
            <el-button
              size="small"
              type="danger"
              :disabled="manageQuestions.length <= 1"
              :loading="deletingQuestionId === q.id"
              @click="handleDeleteQuestion(q)"
            >
              删除
            </el-button>
          </div>
        </div>
      </div>
    </el-dialog>

    <el-dialog v-model="editVisible" title="编辑题目" width="620px">
      <el-form label-position="top">
        <el-form-item label="题型">
          <el-select v-model="editForm.question_type" style="width: 180px" @change="onEditTypeChange">
            <el-option label="单选题" value="single" />
            <el-option label="多选题" value="multiple" />
            <el-option label="判断题" value="true_false" />
          </el-select>
        </el-form-item>
        <el-form-item label="题干">
          <el-input v-model="editForm.stem" type="textarea" :rows="3" />
        </el-form-item>
        <el-form-item label="选项（每行一个，判断题两行；单选/多选四行）">
          <el-input v-model="editForm.optionsText" type="textarea" :rows="4" />
        </el-form-item>
        <el-form-item label="答案（单选填 A-D，多选填 2~3 个字母如 ABD，判断填 A 或 B）">
          <el-input v-model="editForm.answer" style="width: 160px" />
        </el-form-item>
        <el-form-item label="解析">
          <el-input v-model="editForm.explanation" type="textarea" :rows="3" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="editVisible = false">取消</el-button>
        <el-button type="primary" :loading="savingQuestion" @click="saveQuestion">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, watch } from 'vue'
import { useRoute, useRouter, onBeforeRouteLeave } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  ArrowLeft, ArrowRight, Loading, Check, Close, InfoFilled
} from '@element-plus/icons-vue'
import { getQuizQuestions, submitQuizAnswers, generateAdaptiveQuiz, getAdaptiveStrategy, getManageQuestions, updateQuestion, deleteQuestion } from '@/api'

const route = useRoute()
const router = useRouter()
const quizId = computed(() => route.params.id)

const loading = ref(true)
const submitting = ref(false)
const questions = ref([])
const selectedAnswers = ref({})
const currentIndex = ref(0)
const submitted = ref(false)
const result = ref(null)
const submitKey = ref('')
const adaptiveMeta = ref({ strategy: null, selection: [], covered_kps: [] })
const loadAdaptiveMeta = async () => {
  try {
    adaptiveMeta.value = JSON.parse(
      sessionStorage.getItem(`qf_adaptive_meta_${quizId.value}`) || '{}'
    ) || {}
  } catch (e) {
    adaptiveMeta.value = {}
  }
  // 会话缓存失效（刷新页/换设备）时，从服务端策略留痕恢复组卷依据
  if (!adaptiveMeta.value.selection?.length) {
    try {
      const res = await getAdaptiveStrategy(quizId.value)
      adaptiveMeta.value = {
        strategy: res.data,
        selection: res.data.selection || [],
        covered_kps: res.data.covered_kps || [],
      }
    } catch (e) { /* 非自适应练习卷无留痕，忽略 */ }
  }
}

const currentQuestion = computed(() => questions.value[currentIndex.value] || {})
const answeredQuestions = computed(() => {
  const set = new Set()
  Object.keys(selectedAnswers.value).forEach(qid => {
    if (!selectedAnswers.value[qid]) return
    const idx = questions.value.findIndex(q => q.id == qid)
    if (idx !== -1) set.add(idx)
  })
  return set
})
const answeredCount = computed(() => answeredQuestions.value.size)

const optionLetters = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'.split('')
const TYPE_LABELS = { single: '单选题', multiple: '多选题', true_false: '判断题' }
const ERROR_LABELS = {
  blank: '未作答', missing: '漏选（无错选）', extra: '漏选且多选',
  wrong: '多选错项', incorrect: '答案错误',
}
const typeLabel = (t) => TYPE_LABELS[t] || '单选题'
const errorLabel = (e) => ERROR_LABELS[e] || '答案错误'
const formatDuration = (seconds) => {
  const s = Math.max(0, Math.round(seconds || 0))
  const mm = String(Math.floor(s / 60)).padStart(2, '0')
  const ss = String(s % 60).padStart(2, '0')
  return `${mm}:${ss}`
}
const deltaLabel = (delta) => `${delta >= 0 ? '+' : ''}${(delta * 100).toFixed(1)}%`
const includesLetter = (answer, letter) => !!answer && String(answer).toUpperCase().includes(letter)

const scoreClass = computed(() => {
  if (!result.value) return ''
  const rate = result.value.correct_rate
  if (rate >= 0.8) return 'excellent'
  if (rate >= 0.6) return 'good'
  return 'needs-improvement'
})

// 未提交的作答暂存到 localStorage：刷新或误关页面后可恢复
const answersKey = computed(() => `qf_quiz_answers_${quizId.value}`)
const startKey = computed(() => `qf_quiz_start_${quizId.value}`)
const clearSavedAnswers = () => {
  try {
    localStorage.removeItem(answersKey.value)
    localStorage.removeItem(startKey.value)
  } catch (e) { /* ignore */ }
}
const ensureStartAt = () => {
  try {
    if (!localStorage.getItem(startKey.value)) {
      localStorage.setItem(startKey.value, String(Date.now()))
    }
  } catch (e) { /* ignore */ }
}
const elapsedSeconds = () => {
  try {
    const start = Number(localStorage.getItem(startKey.value))
    if (start > 0) return Math.min(86400, Math.max(0, Math.round((Date.now() - start) / 1000)))
  } catch (e) { /* ignore */ }
  return 0
}
const restoreSavedAnswers = () => {
  let saved = null
  try {
    saved = JSON.parse(localStorage.getItem(answersKey.value) || 'null')
  } catch (e) { saved = null }
  if (!saved || typeof saved !== 'object') return
  questions.value.forEach(q => {
    const v = saved[q.id]
    if (typeof v === 'string' && v) selectedAnswers.value[q.id] = v
  })
}
const persistAnswers = () => {
  if (submitted.value || loading.value) return
  try {
    const data = {}
    questions.value.forEach(q => {
      if (selectedAnswers.value[q.id]) data[q.id] = selectedAnswers.value[q.id]
    })
    if (Object.keys(data).length) localStorage.setItem(answersKey.value, JSON.stringify(data))
    else localStorage.removeItem(answersKey.value)
  } catch (e) { /* ignore */ }
}
watch(selectedAnswers, persistAnswers, { deep: true })

const fetchQuestions = async () => {
  loading.value = true
  await loadAdaptiveMeta()
  try {
    const res = await getQuizQuestions(quizId.value)
    questions.value = res.data
    // 初始化答案对象，再恢复本地暂存的未提交作答与计时起点
    questions.value.forEach(q => {
      selectedAnswers.value[q.id] = null
    })
    restoreSavedAnswers()
    ensureStartAt()
  } catch (e) {
    ElMessage.error('获取题目失败，请稍后重试')
    setTimeout(() => router.back(), 1500)
  } finally {
    loading.value = false
  }
}

// 题目加载完成后展示空状态（后端可能没有题目，或格式不匹配）
const showEmptyState = computed(() => !loading.value && !submitted.value && questions.value.length === 0)

const selectAnswer = (questionId, option) => {
  const q = questions.value.find(item => item.id === questionId)
  if (q && q.question_type === 'multiple') {
    const current = selectedAnswers.value[questionId] || ''
    const letters = current.split('').filter(Boolean)
    const next = letters.includes(option)
      ? letters.filter(l => l !== option)
      : [...letters, option].sort()
    selectedAnswers.value[questionId] = next.join('') || null
  } else {
    selectedAnswers.value[questionId] = option
  }
}

const prevQuestion = () => {
  if (currentIndex.value > 0) {
    currentIndex.value--
  }
}

const nextQuestion = () => {
  if (currentIndex.value < questions.value.length - 1) {
    currentIndex.value++
  }
}

const goToQuestion = (idx) => {
  currentIndex.value = idx
}

const submitQuiz = async () => {
  if (submitting.value) return
  const unanswered = questions.value.length - answeredCount.value
  if (unanswered > 0) {
    try {
      await ElMessageBox.confirm(
        `还有 ${unanswered} 题未作答，未作答的题目将按答错计分（计入错题本与知识点掌握度），确定提交吗？`,
        '未答完就提交',
        { confirmButtonText: '仍然提交', cancelButtonText: '继续答题', type: 'warning' }
      )
    } catch {
      return
    }
  }

  submitting.value = true
  // 同一次提交复用同一个幂等键，网络重试不会产生重复答题记录
  if (!submitKey.value) {
    submitKey.value = crypto.randomUUID?.() || `${Date.now()}-${Math.random().toString(16).slice(2)}`
  }
  try {
    // 未作答的题以空串提交，后端按答错处理并保留在答题详情里
    const answers = questions.value.map(q => ({
      question_id: q.id,
      selected: selectedAnswers.value[q.id] || ''
    }))

    const duration = elapsedSeconds()
    const res = await submitQuizAnswers(quizId.value, answers, submitKey.value, duration)
    result.value = res.data
    submitted.value = true
    clearSavedAnswers()
    ElMessage.success('提交成功')
  } catch (e) {
    ElMessage.error('提交失败，请重试')
  } finally {
    submitting.value = false
  }
}

const retrying = ref(false)

// 重做同一套测验会新增作答记录并再次更新掌握度与复习排程，须先明确告知
const retrySameQuiz = async () => {
  try {
    await ElMessageBox.confirm(
      '重做本卷会新增一次作答记录，并再次更新知识点掌握度与复习计划。若不想重复计入统计，请选择「再练一组」。',
      '确认重做本卷',
      { confirmButtonText: '仍要重做', cancelButtonText: '取消', type: 'warning' }
    )
  } catch {
    return
  }
  submitted.value = false
  result.value = null
  submitKey.value = ''
  clearSavedAnswers()
  selectedAnswers.value = {}
  questions.value.forEach(q => {
    selectedAnswers.value[q.id] = null
  })
  currentIndex.value = 0
}

// 通过自适应组卷生成一份新练习卷副本，掌握度与复习排程仍记在原题上
const retryAdaptive = async () => {
  if (retrying.value) return
  retrying.value = true
  const idemKey = crypto.randomUUID?.() || `${Date.now()}-${Math.random().toString(16).slice(2)}`
  try {
    let scope = {}
    try {
      scope = JSON.parse(sessionStorage.getItem(`qf_adaptive_scope_${quizId.value}`) || '{}')
    } catch (e) { /* ignore */ }
    const payload = {
      count: scope.count || questions.value.length || 5,
      focus: scope.focus || 'balanced',
    }
    if (scope.notebook_id) payload.notebook_id = scope.notebook_id
    if (scope.note_id) payload.note_id = scope.note_id
    if (scope.question_types?.length) payload.question_types = scope.question_types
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
    router.push('/quiz/' + practiceId)
  } catch (e) {
    ElMessage.error(e.response?.data?.detail || '生成练习卷失败')
  } finally {
    retrying.value = false
  }
}

// ===== 题目管理（修正 AI 错题 / 单题删除） =====
const manageVisible = ref(false)
const manageLoading = ref(false)
const manageQuestions = ref([])
const editVisible = ref(false)
const savingQuestion = ref(false)
const deletingQuestionId = ref(null)
const editForm = ref({
  id: null, question_type: 'single', stem: '', optionsText: '', answer: '', explanation: ''
})

const loadManageQuestions = async () => {
  manageLoading.value = true
  try {
    const res = await getManageQuestions(quizId.value)
    manageQuestions.value = res.data
  } catch (e) {
    ElMessage.error(e.response?.data?.detail || '获取题目失败')
  } finally {
    manageLoading.value = false
  }
}

const openManage = async () => {
  manageVisible.value = true
  await loadManageQuestions()
}

// 编辑/删除后同步答题页题目，清理已失效的作答选择
const reloadQuestionList = async () => {
  const res = await getQuizQuestions(quizId.value)
  questions.value = res.data
  const ids = new Set(questions.value.map(q => q.id))
  Object.keys(selectedAnswers.value).forEach(k => {
    if (!ids.has(Number(k))) delete selectedAnswers.value[k]
  })
  questions.value.forEach(q => {
    if (!(q.id in selectedAnswers.value)) selectedAnswers.value[q.id] = null
  })
  if (currentIndex.value >= questions.value.length) {
    currentIndex.value = Math.max(0, questions.value.length - 1)
  }
}

const openEditQuestion = (q) => {
  editForm.value = {
    id: q.id,
    question_type: q.question_type || 'single',
    stem: q.stem || '',
    optionsText: (q.options || []).join('\n'),
    answer: q.answer || '',
    explanation: q.explanation || ''
  }
  editVisible.value = true
}

const onEditTypeChange = (t) => {
  const lines = editForm.value.optionsText.split('\n').filter(x => x.trim())
  if (t === 'true_false') {
    editForm.value.optionsText = '正确\n错误'
  } else {
    const base = lines.slice(0, 4)
    while (base.length < 4) base.push('')
    editForm.value.optionsText = base.join('\n')
  }
}

const saveQuestion = async () => {
  if (!editForm.value.stem.trim()) {
    ElMessage.warning('题干不能为空')
    return
  }
  const options = editForm.value.optionsText.split('\n').map(x => x.trim()).filter(Boolean)
  if (!options.length) {
    ElMessage.warning('选项不能为空')
    return
  }
  savingQuestion.value = true
  try {
    await updateQuestion(quizId.value, editForm.value.id, {
      question_type: editForm.value.question_type,
      stem: editForm.value.stem,
      options,
      answer: editForm.value.answer,
      explanation: editForm.value.explanation
    })
    ElMessage.success('题目已更新')
    editVisible.value = false
    await loadManageQuestions()
    await reloadQuestionList()
  } catch (e) {
    const data = e.response?.data
    const first = data && typeof data === 'object' ? Object.values(data).flat()[0] : null
    ElMessage.error(String(data?.detail || first || '保存失败'))
  } finally {
    savingQuestion.value = false
  }
}

const handleDeleteQuestion = async (q) => {
  try {
    await ElMessageBox.confirm('确定删除这道题目吗？删除后无法恢复。', '删除题目', {
      confirmButtonText: '删除', cancelButtonText: '取消', type: 'warning'
    })
  } catch {
    return
  }
  deletingQuestionId.value = q.id
  try {
    await deleteQuestion(quizId.value, q.id)
    ElMessage.success('题目已删除')
    await loadManageQuestions()
    await reloadQuestionList()
  } catch (e) {
    ElMessage.error(e.response?.data?.detail || '删除失败')
  } finally {
    deletingQuestionId.value = null
  }
}

onMounted(fetchQuestions)

// 在 /quiz/:id 之间跳转时 Vue Router 复用同一组件实例，需重置状态并重新加载新练习卷
watch(() => route.params.id, (newId, oldId) => {
  if (!newId || newId === oldId) return
  submitted.value = false
  result.value = null
  submitKey.value = ''
  selectedAnswers.value = {}
  currentIndex.value = 0
  retrying.value = false
  fetchQuestions()
})

onBeforeRouteLeave((to, from, next) => {
  if (!submitted.value && Object.values(selectedAnswers.value).some(Boolean)) {
    ElMessageBox.confirm('你有未提交的答案，确定要离开吗？', '提示', {
      confirmButtonText: '离开',
      cancelButtonText: '继续答题',
      type: 'warning'
    }).then(() => next()).catch(() => next(false))
  } else {
    next()
  }
})
</script>

<style scoped>
.quiz-page {
  min-height: 100vh;
  background: #f5f5f7;
  padding: 24px;
}

.page-header {
  display: flex;
  align-items: center;
  gap: 16px;
  margin-bottom: 24px;
}

.page-header h2 {
  margin: 0;
  font-size: 22px;
  font-weight: 600;
  color: #1d1d1f;
}

.quiz-info {
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 10px;
}

.score-rule {
  font-size: 12px;
  color: #86868b;
}

.manage-body {
  max-height: 60vh;
  overflow-y: auto;
}

.manage-item {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 14px;
  padding: 12px 0;
  border-bottom: 1px solid #eee;
}

.manage-item:last-child {
  border-bottom: none;
}

.manage-main {
  min-width: 0;
  flex: 1;
}

.manage-meta {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 6px;
}

.manage-idx {
  font-size: 12px;
  color: #86868b;
}

.manage-stem {
  margin: 0 0 6px;
  font-size: 14px;
  line-height: 1.55;
  color: #1d1d1f;
  word-break: break-word;
}

.manage-answer {
  margin: 0;
  font-size: 12px;
  color: #515154;
  line-height: 1.6;
  word-break: break-word;
}

.manage-explanation {
  display: block;
  color: #86868b;
}

.manage-actions {
  display: flex;
  gap: 8px;
  flex-shrink: 0;
}

.loading-wrap {
  max-width: 800px;
  margin: 40px auto;
  padding: 24px;
  background: #fff;
  border-radius: 16px;
}

.quiz-content {
  max-width: 800px;
  margin: 0 auto;
}

.question-card {
  border-radius: 16px;
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.06);
}

.question-card :deep(.el-card__body) {
  padding: 32px;
}

.question-header {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 20px;
}

.question-hint {
  color: #909399;
  font-size: 13px;
}

.question-id {
  margin-left: auto;
  color: #909399;
  font-size: 14px;
}

.question-stem {
  margin: 0 0 24px;
  font-size: 18px;
  font-weight: 500;
  color: #1d1d1f;
  line-height: 1.6;
}

.options-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.option-item {
  display: flex;
  align-items: center;
  gap: 16px;
  padding: 16px 20px;
  background: #f5f5f7;
  border: 2px solid transparent;
  border-radius: 12px;
  cursor: pointer;
  transition: all 0.3s ease;
}

.option-item:hover {
  background: #e8e8ed;
  border-color: #1d1d1f;
}

.option-item.selected {
  background: #e8e8ed;
  border-color: #1d1d1f;
}

.option-badge {
  width: 32px;
  height: 32px;
  display: flex;
  align-items: center;
  justify-content: center;
  background: #fff;
  border-radius: 8px;
  font-weight: 600;
  color: #1d1d1f;
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.08);
}

.option-item.selected .option-badge {
  background: #1d1d1f;
  color: #fff;
}

.option-text {
  flex: 1;
  font-size: 15px;
  color: #1d1d1f;
}

.navigation {
  display: flex;
  justify-content: center;
  align-items: center;
  gap: 16px;
  margin-top: 32px;
  padding: 20px;
  background: #fff;
  border-radius: 16px;
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.06);
}

.page-dots {
  display: flex;
  gap: 8px;
}

.dot {
  width: 12px;
  height: 12px;
  border-radius: 50%;
  background: #d2d2d7;
  cursor: pointer;
  transition: all 0.3s ease;
}

.dot.active {
  background: #1d1d1f;
  transform: scale(1.2);
}

.dot.answered {
  background: #86868b;
}

.submitting-wrap {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  min-height: 400px;
  color: #86868b;
}

.submitting-wrap .el-icon {
  font-size: 48px;
  margin-bottom: 16px;
}

.result-content {
  max-width: 800px;
  margin: 0 auto;
}

.result-card {
  border-radius: 16px;
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.06);
}

.result-card :deep(.el-card__body) {
  padding: 32px;
}

.result-header {
  display: flex;
  align-items: center;
  gap: 32px;
}

.score-circle {
  width: 120px;
  height: 120px;
  border-radius: 50%;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  background: #f5f5f7;
  flex-shrink: 0;
}

.score-circle.excellent {
  background: #67c23a;
  color: #fff;
}

.score-circle.good {
  background: #e6a23c;
  color: #fff;
}

.score-circle.needs-improvement {
  background: #f56c6c;
  color: #fff;
}

.score-value {
  font-size: 36px;
  font-weight: 700;
}

.score-total {
  font-size: 16px;
  opacity: 0.8;
}

.result-info h3 {
  margin: 0 0 8px;
  font-size: 24px;
  font-weight: 600;
  color: #1d1d1f;
}

.correct-rate {
  margin: 0;
  font-size: 16px;
  color: #1d1d1f;
  font-weight: 500;
}

.partial-tip {
  margin: 6px 0 0;
  font-size: 12px;
  color: #6e7a73;
}

.breakdown-panel {
  margin-top: 18px;
  padding: 12px 16px;
  border-radius: 8px;
  background: #f6f8f6;
  border: 1px solid #e2e8e3;
}

.breakdown-title {
  font-size: 13px;
  font-weight: 600;
  color: #1f5c4a;
  margin-right: 8px;
}

.breakdown-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  color: #4a5750;
}

.breakdown-row + .breakdown-row {
  margin-top: 8px;
}

.breakdown-chip {
  padding: 2px 8px;
  border-radius: 4px;
  background: #fff;
  border: 1px solid #dfe6e0;
}

.answers-review {
  margin-top: 24px;
}

.answers-review h4 {
  margin: 0 0 16px;
  font-size: 16px;
  font-weight: 600;
  color: #1d1d1f;
}

.review-item {
  padding: 20px;
  background: #f5f5f7;
  border-radius: 12px;
  margin-bottom: 16px;
  border-left: 4px solid #e0e0e0;
}

.review-item.correct {
  border-left-color: #67c23a;
  background: rgba(103, 194, 58, 0.05);
}

.review-item.wrong {
  border-left-color: #f56c6c;
  background: rgba(245, 108, 108, 0.05);
}

.review-header {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 12px;
}

.review-num {
  color: #909399;
  font-size: 13px;
}

.review-stem {
  margin: 0 0 12px;
  font-size: 15px;
  color: #1d1d1f;
}

.review-options {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.review-option {
  padding: 8px 12px;
  background: #fff;
  border-radius: 8px;
  font-size: 14px;
  color: #86868b;
}

.review-option.correct {
  background: rgba(103, 194, 58, 0.15);
  color: #67c23a;
  font-weight: 500;
}

.review-option.wrong {
  background: rgba(245, 108, 108, 0.15);
  color: #f56c6c;
}

.review-explanation {
  margin-top: 12px;
  padding: 12px;
  background: #fff;
  border-radius: 8px;
  font-size: 14px;
  color: #86868b;
  display: flex;
  align-items: flex-start;
  gap: 8px;
}

.review-explanation .el-icon {
  color: #86868b;
  margin-top: 2px;
}

.answer-compare {
  margin-top: 12px;
  display: flex;
  flex-wrap: wrap;
  gap: 20px;
  font-size: 13px;
  color: #4a5750;
}

.text-success { color: #1f7a4c; }
.text-danger { color: #c94545; }
.delta-up { color: #1f7a4c; }
.delta-down { color: #c94545; }
.duration-text { font-size: 13px; color: #6e7a73; font-weight: 400; }

.result-actions {
  display: flex;
  justify-content: center;
  gap: 16px;
  margin-top: 32px;
}

.result-actions .el-button {
  padding: 12px 32px;
  border-radius: 12px;
}

:deep(.el-button--primary) {
  background: #1d1d1f;
  border: none;
}

:deep(.el-button--success) {
  background: #67c23a;
  border: none;
}

/* ============ Mobile: <= 768px ============ */
@media (max-width: 768px) {
  .quiz-page {
    padding: 12px;
  }

  .page-header {
    flex-wrap: wrap;
    gap: 8px;
    margin-bottom: 16px;
  }

  .page-header h2 {
    font-size: 18px;
  }

  .quiz-info {
    margin-left: 0;
    width: 100%;
    order: 3;
  }

  .question-card :deep(.el-card__body) {
    padding: 20px 16px;
  }

  .question-stem {
    font-size: 16px;
    margin-bottom: 16px;
  }

  .option-item {
    padding: 14px 16px;
    gap: 12px;
  }

  .option-badge {
    width: 28px;
    height: 28px;
    font-size: 13px;
  }

  .option-text {
    font-size: 14px;
  }

  .dot {
    width: 16px;
    height: 16px;
    padding: 14px;
    background-clip: content-box;
  }

  .page-dots {
    gap: 2px;
  }

  .navigation {
    padding: 16px;
    gap: 10px;
  }

  .result-card :deep(.el-card__body) {
    padding: 20px 16px;
  }

  .result-header {
    flex-direction: column;
    align-items: center;
    gap: 20px;
    text-align: center;
  }

  .score-circle {
    width: 100px;
    height: 100px;
  }

  .score-value {
    font-size: 30px;
  }

  .result-info h3 {
    font-size: 20px;
  }

  .result-actions {
    flex-wrap: wrap;
    gap: 12px;
  }

  .result-actions .el-button {
    flex: 1;
    min-width: 120px;
    padding: 10px 20px;
  }
}
</style>

<style scoped>
/* ===== study desk quiz ===== */
.quiz-page {
  min-height: auto;
  padding: 0;
  background: transparent;
}

.page-header h2 {
  font-size: 30px;
  font-weight: 800;
  letter-spacing: -0.03em;
}

.question-card,
.result-card,
.navigation {
  position: relative;
  border: 1px solid var(--qf-line);
  border-radius: 3px;
  background: var(--qf-surface);
  box-shadow: none;
}

.question-card::before,
.result-card::before {
  content: "";
  position: absolute;
  top: -1px;
  left: 22px;
  width: 56px;
  height: 4px;
  background: var(--qf-primary);
}

.question-card :deep(.el-card__body),
.result-card :deep(.el-card__body) {
  padding: 30px;
}

.question-stem {
  font-size: 21px;
  font-weight: 700;
  letter-spacing: -0.015em;
  line-height: 1.65;
  color: var(--qf-ink);
}

.option-item {
  padding: 15px 18px;
  background: var(--qf-surface);
  border: 1px solid var(--qf-line);
  border-radius: 3px;
  gap: 14px;
}

.option-item:hover {
  background: var(--qf-primary-soft);
  border-color: var(--qf-primary);
}

.option-item.selected {
  background: var(--qf-primary);
  border-color: var(--qf-primary);
}

.option-badge {
  width: 30px;
  height: 30px;
  border-radius: 2px;
  border: 1px solid var(--qf-line);
  background: transparent;
  box-shadow: none;
  font-family: var(--qf-mono);
  font-size: 13px;
  font-weight: 700;
  color: var(--qf-ink);
}

.option-item.selected .option-badge {
  background: rgba(255, 255, 255, 0.16);
  border-color: rgba(255, 255, 255, 0.4);
  color: #fff;
}

.option-item.selected .option-text {
  color: #fff;
}

.navigation {
  padding: 16px 20px;
  gap: 20px;
}

.dot {
  width: 10px;
  height: 10px;
  border-radius: 1px;
  background: var(--qf-line);
}

.dot.answered {
  background: var(--qf-muted);
}

.dot.active {
  background: var(--qf-primary);
  transform: scale(1.25);
}

.review-item {
  border-radius: 3px;
  border-left-width: 3px;
  background: var(--qf-paper);
}

.review-item.correct {
  border-left-color: var(--qf-primary);
  background: var(--qf-primary-soft);
}

.review-item.wrong {
  border-left-color: var(--qf-danger);
  background: var(--qf-danger-soft);
}

.score-circle {
  border-radius: 2px;
  background: var(--qf-paper);
}

.adaptive-basis {
  margin-bottom: 16px;
}

.adaptive-basis :deep(.el-collapse-item__header) {
  font-size: 13px;
  color: #515154;
}

.basis-covered {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 12px;
  align-items: center;
  padding: 4px 0 10px;
  border-bottom: 1px solid #f0f0f2;
  margin-bottom: 8px;
}

.basis-covered-title {
  font-size: 12px;
  font-weight: 600;
  color: #515154;
}

.basis-item {
  padding: 10px 0;
  border-bottom: 1px solid #f0f0f2;
}

.basis-item:last-child {
  border-bottom: none;
}

.basis-line {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.basis-stem {
  font-size: 13px;
  color: #1d1d1f;
  flex: 1;
  min-width: 180px;
}

.basis-score {
  font-size: 12px;
  color: #86868b;
}

.basis-kps {
  margin-top: 6px;
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
}

.basis-kp {
  font-size: 12px;
  color: #6e6e73;
}

@media (max-width: 768px) {
  .quiz-page {
    padding: 0;
  }

  .page-header h2 {
    font-size: 20px;
  }

  .question-card :deep(.el-card__body),
  .result-card :deep(.el-card__body) {
    padding: 20px 16px;
  }

  .question-stem {
    font-size: 17px;
  }
}
</style>