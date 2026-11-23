import axios from 'axios'

const api = axios.create({
  baseURL: '/api',
  timeout: 30000
})

api.interceptors.response.use(
  response => response,
  error => {
    const status = error?.response?.status
    const url = error?.config?.url || ''
    const isAuthProbe = url.includes('/auth/me') || url.includes('/auth/login')
    if (status === 401 && !isAuthProbe && !window.location.pathname.startsWith('/login')) {
      const redirect = encodeURIComponent(window.location.pathname + window.location.search)
      window.location.assign(`/login?redirect=${redirect}`)
    }
    return Promise.reject(error)
  }
)

export default api

// Auth
export const login = (username, password) =>
  api.post('/auth/login', { username, password })

export const logout = () => api.post('/auth/logout')

export const getMe = () => api.get('/auth/me')

export const changePassword = (oldPassword, newPassword) =>
  api.post('/auth/password', { old_password: oldPassword, new_password: newPassword })

// Admin accounts
export const getAdminUsers = (includeDeleted = false) =>
  api.get('/admin/users', { params: { include_deleted: includeDeleted } })

export const createAdminUser = (data) => api.post('/admin/users', data)

export const deleteAdminUser = (id) => api.delete(`/admin/users/${id}`)

// Daily review plan
export const getDailyPlan = () => api.get('/student/daily-plan')

export const getStudentDailyPlan = (id, params) =>
  api.get(`/teacher/students/${id}/daily-plan`, { params })

// Teacher: students and assignments
export const getTeacherStudents = () => api.get('/teacher/students')

export const createTeacherStudent = (data) => api.post('/teacher/students', data)

export const bulkCreateStudents = (csvText) =>
  api.post('/teacher/students/bulk', { csv_text: csvText }, { timeout: 120000 })

export const resetStudentPassword = (id) =>
  api.post(`/teacher/students/${id}/reset-password`)

export const updateStudentStatus = (id, status) =>
  api.patch(`/teacher/students/${id}/status`, { status })

export const updateTeacherStudent = (id, data) =>
  api.patch(`/teacher/students/${id}`, data)

export const getStudentOverview = (id) => api.get(`/teacher/students/${id}/overview`)

export const getWordLists = () => api.get('/word-lists')

export const createAssignment = (data) => api.post('/teacher/assignments', data)

export const createAssignmentsBatch = (data) =>
  api.post('/teacher/assignments/batch', data)

export const updateAssignment = (id, data) =>
  api.patch(`/teacher/assignments/${id}`, data)

export const cancelAssignment = (id, reason = '') =>
  api.post(`/teacher/assignments/${id}/cancel`, { reason })

export const getTeacherAssignments = () => api.get('/teacher/assignments')

export const getMyAssignments = () => api.get('/assignments/mine')

export const getAssignment = (id) => api.get(`/assignments/${id}`)

// Lessons / schedule
export const getTeacherSchedule = (params) => api.get('/teacher/schedule', { params })

export const getStudentSchedule = (params) => api.get('/student/schedule', { params })

export const getLesson = (id) => api.get(`/teacher/lessons/${id}`)

export const createLesson = (data) => api.post('/teacher/lessons', data)

export const updateLesson = (id, data) => api.patch(`/teacher/lessons/${id}`, data)

export const createMakeup = (id, data) => api.post(`/teacher/lessons/${id}/makeup`, data)

export const getStudentLessons = (id, params) =>
  api.get(`/teacher/students/${id}/lessons`, { params })

// Audit logs
export const getLoginLogs = (params) => api.get('/admin/login-logs', { params })

export const getAuditLogs = (params) => api.get('/admin/audit-logs', { params })

export const getTeacherAuditLogs = (params) => api.get('/teacher/audit-logs', { params })

export const getAuditActions = () => api.get('/admin/audit-logs/actions')

export const getAccessLogs = (params) => api.get('/admin/access-logs', { params })

export const getAccessLogRoutes = () => api.get('/admin/access-logs/routes')

export const exportAuditLogs = (params) =>
  api.get('/admin/audit-logs/export', { params, responseType: 'blob', timeout: 120000 })

// Practice sessions (server authoritative)
export const startPracticeSession = (data) => api.post('/practice/sessions', data)

export const getActivePracticeSession = () => api.get('/practice/sessions/active')

export const submitPracticeAnswer = (sessionId, data) =>
  api.post(`/practice/sessions/${sessionId}/answers`, data)

export const advancePracticeSession = (sessionId, data) =>
  api.post(`/practice/sessions/${sessionId}/advance`, data)

export const abandonPracticeSession = (sessionId) =>
  api.post(`/practice/sessions/${sessionId}/abandon`)

export const getPracticeSessions = (params) => api.get('/practice/sessions', { params })

export const getPracticeSession = (id) => api.get(`/practice/sessions/${id}`)

export const deletePracticeSession = (id) => api.delete(`/practice/sessions/${id}`)

// Word APIs
export const getLists = () => api.get('/lists')

export const searchWords = (params) => api.get('/words', { params })

export const getWord = (id) => api.get(`/words/${id}`)

export const getWordAudio = (id) => `/api/words/${id}/audio`

export const getCnAudio = (id) => `/api/words/${id}/cn-audio`

export const getExampleAudio = (id) => `/api/words/${id}/example-audio`

export const createWord = (data) => api.post('/words', data)

export const lookupWord = (data) =>
  api.post('/words/lookup', data, { timeout: 30000 })

export const updateWord = (id, data) => api.put(`/words/${id}`, data)

export const deleteWord = (id) => api.delete(`/words/${id}`)

export const deleteWords = (ids) => api.post('/words/batch-delete', { ids })

export const fillExamples = (data) =>
  api.post('/words/fill-examples', data, { timeout: 300000 })

export const getLocalModelStatus = () =>
  api.get('/words/local-model', { timeout: 5000 })

// Local model endpoint settings (admin only)
export const getLocalLlmSettings = () =>
  api.get('/admin/settings/local-llm', { timeout: 8000 })

export const saveLocalLlmSettings = (data) =>
  api.put('/admin/settings/local-llm', data, { timeout: 15000 })

export const testLocalLlm = (data) =>
  api.post('/admin/settings/local-llm/test', data, { timeout: 45000 })

export const resetLocalLlmSettings = () =>
  api.post('/admin/settings/local-llm/reset', null, { timeout: 45000 })

export const parseRoots = (data) =>
  api.post('/words/roots/parse', data, { timeout: 200000 })

export const fillRoots = (data) =>
  api.post('/words/fill-roots', data, { timeout: 300000 })

export const getRootsStats = (params) =>
  api.get('/words/roots-stats', { params })

export const clearExample = (id) => api.post(`/words/${id}/clear-example`)

export const regenerateExample = (id, provider = 'local') =>
  api.post(`/words/${id}/regenerate-example`, null, {
    params: { provider },
    timeout: 200000
  })

export const getMissingExampleCount = (params) =>
  api.get('/words/missing-examples/count', { params })

export const getExampleStats = (params) =>
  api.get('/words/example-stats', { params })

export const getAudioStats = (params) =>
  api.get('/words/audio-stats', { params })

export const getRandomWords = (params) => api.get('/words/random', { params })

export const getSources = () => api.get('/words/sources')

// Async generation tasks (admin only)
export const createGenerationTasks = (data) => api.post('/generation/tasks', data)

export const createGenerationBatch = (data) => api.post('/generation/batches', data)

export const getGenerationTask = (id) => api.get(`/generation/tasks/${id}`)

export const getGenerationTasks = (params) =>
  api.get('/generation/tasks', { params })

export const getGenerationStatus = () => api.get('/generation/status')

export const retryGenerationTask = (id, force = false) =>
  api.post(`/generation/tasks/${id}/retry`, null, { params: { force } })

export const cancelGenerationBatch = (id) =>
  api.post(`/generation/batches/${id}/cancel`)

// Source files
export const getFiles = () => api.get('/files')

export const deleteFile = (name, withWords = false) =>
  api.delete(`/files/${encodeURIComponent(name)}`, {
    params: { confirm: true, with_words: withWords }
  })

// 资料目录（逻辑目录）
export const getFileDirs = () => api.get('/files/dirs')

export const createFileDir = (name) => api.post('/files/dirs', { name })

export const renameFileDir = (id, name) => api.patch(`/files/dirs/${id}`, { name })

export const deleteFileDir = (id) =>
  api.delete(`/files/dirs/${id}`, { params: { confirm: true } })

export const updateFile = (name, data) =>
  api.patch(`/files/${encodeURIComponent(name)}`, data)

export const batchMoveFiles = (names, dirId) =>
  api.post('/files/batch-move', { names, dir_id: dirId })

export const checkFileName = (name) =>
  api.get('/files/name-check', { params: { name } })

// Quiz API
export const generateQuiz = (data) => api.post('/quiz', data)

// Study marks (熟词本 / 错题本)
export const getMarks = (kind) => api.get('/marks', { params: { kind } })

export const getMarkCounts = () => api.get('/marks/counts')

export const getStatsOverview = () => api.get('/stats/overview')

export const addMark = (kind, wordId) => api.post(`/marks/${kind}/${wordId}`)

export const removeMark = (kind, wordId) => api.delete(`/marks/${kind}/${wordId}`)

export const clearWrongMarks = () => api.post('/marks/wrong/clear')

export const importWrongMarks = (ids) => api.post('/marks/import', { ids })

// Local offline dictionary (public, guests allowed)
export const lookupDict = (word) => api.get('/dict/lookup', { params: { word } })

export const searchDict = (params) => api.get('/dict/search', { params })

export const suggestDict = (params) => api.get('/dict/suggest', { params })

export const getDictStats = () => api.get('/dict/stats')

export const getDictAudio = (word) =>
  `/api/dict/audio?word=${encodeURIComponent(word)}`

// PDF import
export const previewPdf = (file, onUploadProgress, dirId = 0, fileName = '') =>
  api.post('/import/pdf/preview', file, {
    params: { file_name: fileName || file.name, dir_id: dirId },
    headers: { 'Content-Type': 'application/pdf' },
    timeout: 120000,
    onUploadProgress
  })

export const commitPdf = (data) => api.post('/import/pdf/commit', data)
