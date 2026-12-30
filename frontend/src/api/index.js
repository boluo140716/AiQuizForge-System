import axios from 'axios'

// ========== 笔记本 API ==========
export const getNotebooks = () => axios.get('/api/v1/notebooks/')
export const createNotebook = (data) => axios.post('/api/v1/notebooks/', data)
export const updateNotebook = (id, data) => axios.put(`/api/v1/notebooks/${id}/`, data)
export const deleteNotebook = (id) => axios.delete(`/api/v1/notebooks/${id}/`)
export const reorderNotebooks = (ids) => axios.post('/api/v1/notebooks/reorder/', { ids })

// ========== 笔记 API ==========
export const getNotes = (params) => axios.get('/api/v1/notes/', { params })
export const getNoteDetail = (id) => axios.get(`/api/v1/notes/${id}/`)
export const createNote = (data) => axios.post('/api/v1/notes/', data)
export const updateNote = (id, data) => axios.patch(`/api/v1/notes/${id}/`, data)
export const deleteNote = (id) => axios.delete(`/api/v1/notes/${id}/`)
export const getNoteTags = () => axios.get('/api/v1/notes/tags/')
export const bulkDeleteNotes = (ids) => axios.post('/api/v1/notes/bulk-delete/', { ids })
export const bulkMoveNotes = (ids, notebook) => axios.post('/api/v1/notes/bulk-move/', { ids, notebook })
export const bulkTagNotes = (ids, tags) => axios.post('/api/v1/notes/bulk-tag/', { ids, tags })
export const uploadNoteImage = (file) => {
  const form = new FormData()
  form.append('image', file)
  return axios.post('/api/v1/notes/upload-image/', form, {
    headers: { 'Content-Type': 'multipart/form-data' }
  })
}
export const getNoteVersions = (id) => axios.get(`/api/v1/notes/${id}/versions/`)
export const restoreNoteVersion = (id, versionId) =>
  axios.post(`/api/v1/notes/${id}/versions/${versionId}/restore/`)

// ========== 用户 API ==========
export const getUserProfile = () => axios.get('/api/v1/auth/profile/')
export const getCurrentUser = () => axios.get('/api/v1/auth/me/')
export const updateProfile = (formData) =>
  axios.patch('/api/v1/auth/me/', formData, {
    headers: { 'Content-Type': 'multipart/form-data' }
  })
export const clearAvatar = () => axios.patch('/api/v1/auth/me/', { avatar: null })
export const changePassword = (data) => axios.post('/api/v1/auth/change-password/', data)
export const changeEmail = (data) => axios.post('/api/v1/auth/change-email/', data)
export const logoutAll = () => axios.post('/api/v1/auth/logout-all/', {})
export const sendEmailCode = (data) => axios.post('/api/v1/auth/email-code/', data)

// ========== 测验 API ==========
export const generateQuiz = (noteId, questionCount = 5, idempotencyKey = '', questionTypes = ['single'], typeCounts = null) =>
  axios.post(
    `/api/v1/quizzes/generate/${noteId}/`,
    {
      question_count: questionCount,
      question_types: questionTypes,
      ...(typeCounts ? { question_type_counts: typeCounts } : {}),
    },
    idempotencyKey ? { headers: { 'Idempotency-Key': idempotencyKey } } : undefined
  )

export const generateAdaptiveQuiz = (payload, idempotencyKey = '') =>
  axios.post(
    '/api/v1/quizzes/adaptive/',
    payload,
    idempotencyKey ? { headers: { 'Idempotency-Key': idempotencyKey } } : undefined
  )

export const getAdaptiveStrategy = (quizId) =>
  axios.get(`/api/v1/quizzes/${quizId}/adaptive-strategy/`)

export const getMastery = () => axios.get('/api/v1/learning/mastery/')
export const getLearningOverview = () => axios.get('/api/v1/learning/overview/')
export const getLearningCurve = (includePractice = false, params = {}) =>
  axios.get('/api/v1/learning/curve/', {
    params: { include_practice: includePractice ? 1 : 0, ...params },
  })
export const getReviewDue = (params = {}) =>
  axios.get('/api/v1/learning/review/due/', { params })
export const startReviewPractice = (count = 10, idempotencyKey = '', params = {}) =>
  axios.post(
    '/api/v1/learning/review/practice/',
    { count, ...params },
    idempotencyKey ? { headers: { 'Idempotency-Key': idempotencyKey } } : undefined
  )

export const getQuizStatus = (quizId) =>
  axios.get(`/api/v1/quizzes/${quizId}/status/`)

export const getStreamTicket = (quizId) =>
  axios.post(`/api/v1/quizzes/${quizId}/stream-ticket/`)

export const cancelQuizGeneration = (quizId) =>
  axios.post(`/api/v1/quizzes/${quizId}/cancel-delete/`)

export const deleteQuiz = (quizId) =>
  axios.post(`/api/v1/quizzes/${quizId}/delete/`)

export const retryQuiz = (quizId) =>
  axios.post(`/api/v1/quizzes/${quizId}/retry/`)

export const getQuizQuestions = (quizId) =>
  axios.get(`/api/v1/quizzes/${quizId}/questions/`)

export const getManageQuestions = (quizId) =>
  axios.get(`/api/v1/quizzes/${quizId}/manage-questions/`)

export const updateQuestion = (quizId, questionId, data) =>
  axios.patch(`/api/v1/quizzes/${quizId}/questions/${questionId}/`, data)

export const deleteQuestion = (quizId, questionId) =>
  axios.delete(`/api/v1/quizzes/${quizId}/questions/${questionId}/`)

export const submitQuizAnswers = (quizId, answers, idempotencyKey = '', durationSeconds = 0) =>
  axios.post(
    `/api/v1/quizzes/${quizId}/attempt/`,
    { answers, duration_seconds: durationSeconds },
    idempotencyKey ? { headers: { 'Idempotency-Key': idempotencyKey } } : undefined
  )

export const getQuizAttempts = (quizId, params = {}) =>
  axios.get(`/api/v1/quizzes/${quizId}/attempts/`, { params })

export const getQuizReview = (quizId) =>
  axios.get(`/api/v1/quizzes/${quizId}/review/`)

export const getQuizHistory = () =>
  axios.get('/api/v1/quizzes/')

// ========== 错题本 API ==========
export const getWrongQuestions = (params) =>
  axios.get('/api/v1/wrong-questions/list/', { params })

export const rePracticeWrong = (data, idempotencyKey = '') =>
  axios.post(
    '/api/v1/wrong-questions/re-practice/',
    data,
    idempotencyKey ? { headers: { 'Idempotency-Key': idempotencyKey } } : undefined
  )

export const getWrongQuestionTags = () =>
  axios.get('/api/v1/wrong-questions/tags/')

export const removeWrongQuestion = (wrongId, dropSchedule = false) =>
  axios.delete(`/api/v1/wrong-questions/${wrongId}/remove/`, {
    params: dropSchedule ? { drop_schedule: 1 } : {},
  })

export const bulkRemoveWrongQuestions = (ids, dropSchedule = false) =>
  axios.post('/api/v1/wrong-questions/bulk-remove/', {
    ids,
    drop_schedule: dropSchedule,
  })

// ========== 互操作 API ==========
export const importNotes = (formData) =>
  axios.post('/api/v1/io/import/', formData)

export const exportQuestions = () =>
  axios.get('/api/v1/io/export/', { responseType: 'blob' })

export const exportNotesZip = () =>
  axios.get('/api/v1/io/export-notes/', { responseType: 'blob' })

// ========== 回收站 ==========
export const getTrash = (params) => axios.get('/api/v1/trash/', { params })
export const restoreTrashItem = (kind, id) => axios.post(`/api/v1/trash/${kind}/${id}/`)
export const purgeTrashItem = (kind, id) => axios.delete(`/api/v1/trash/${kind}/${id}/`)
export const batchTrash = (kind, action, ids) =>
  axios.post('/api/v1/trash/batch/', { kind, action, ids })

// ========== 学习数据导出与回灌 ==========
export const exportLearningData = () =>
  axios.get('/api/v1/learning/export/', { responseType: 'blob' })
export const importLearningData = (data) =>
  axios.post('/api/v1/learning/import/', data, { headers: { 'Content-Type': 'application/json' } })