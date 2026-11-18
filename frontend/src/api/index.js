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

export const getRandomWords = (params) => api.get('/words/random', { params })

export const getSources = () => api.get('/words/sources')

// Source files
export const getFiles = () => api.get('/files')

export const deleteFile = (name, withWords = false) =>
  api.delete(`/files/${encodeURIComponent(name)}`, {
    params: { confirm: true, with_words: withWords }
  })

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
export const previewPdf = (file, onUploadProgress) =>
  api.post('/import/pdf/preview', file, {
    params: { file_name: file.name },
    headers: { 'Content-Type': 'application/pdf' },
    timeout: 120000,
    onUploadProgress
  })

export const commitPdf = (data) => api.post('/import/pdf/commit', data)
