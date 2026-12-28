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
        <el-tag type="info">第 {{ currentIndex + 1 }} / {{ questions.length }} 题</el-tag>
      </div>
    </div>

    <!-- 加载状态 -->
    <div v-if="loading" class="loading-wrap">
      <el-skeleton :rows="6" animated />
    </div>

    <!-- 答题卡片 -->
    <div v-else-if="!submitted && questions.length > 0" class="quiz-content">
      <el-card class="question-card">
        <div class="question-header">
          <el-tag type="warning" size="small">{{ typeLabel(currentQuestion.question_type) }}</el-tag>
          <span v-if="currentQuestion.question_type === 'multiple'" class="question-hint">可多选，全部选对才得分</span>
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
          :disabled="answeredCount < questions.length"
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
            <p class="correct-rate">正确率：{{ (result.correct_rate * 100).toFixed(0) }}%</p>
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
  </div>
</template>

<script setup>
import { ref, computed, onMounted, watch } from 'vue'
import { useRoute, useRouter, onBeforeRouteLeave } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  ArrowLeft, ArrowRight, Loading, Check, Close, InfoFilled
} from '@element-plus/icons-vue'
import { getQuizQuestions, submitQuizAnswers, generateAdaptiveQuiz } from '@/api'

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
const typeLabel = (t) => TYPE_LABELS[t] || '单选题'
const includesLetter = (answer, letter) => !!answer && String(answer).toUpperCase().includes(letter)

const scoreClass = computed(() => {
  if (!result.value) return ''
  const rate = result.value.correct_rate
  if (rate >= 0.8) return 'excellent'
  if (rate >= 0.6) return 'good'
  return 'needs-improvement'
})

const fetchQuestions = async () => {
  loading.value = true
  try {
    const res = await getQuizQuestions(quizId.value)
    questions.value = res.data
    // 初始化答案对象
    questions.value.forEach(q => {
      selectedAnswers.value[q.id] = null
    })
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
  if (answeredCount.value < questions.value.length) {
    ElMessage.warning('请完成所有题目后再提交')
    return
  }

  submitting.value = true
  // 同一次提交复用同一个幂等键，网络重试不会产生重复答题记录
  if (!submitKey.value) {
    submitKey.value = crypto.randomUUID?.() || `${Date.now()}-${Math.random().toString(16).slice(2)}`
  }
  try {
    const answers = Object.entries(selectedAnswers.value)
      .filter(([_, selected]) => Boolean(selected))
      .map(([questionId, selected]) => ({
        question_id: parseInt(questionId),
        selected
      }))

    const res = await submitQuizAnswers(quizId.value, answers, submitKey.value)
    result.value = res.data
    submitted.value = true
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
  try {
    const res = await generateAdaptiveQuiz({ count: questions.value.length || 5 })
    router.push('/quiz/' + res.data.practice_quiz_id)
  } catch (e) {
    ElMessage.error(e.response?.data?.detail || '生成练习卷失败')
  } finally {
    retrying.value = false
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