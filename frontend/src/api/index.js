import axios from 'axios'

const api = axios.create({
  baseURL: '/api',
  timeout: 30000
})

export default api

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

export const addMark = (kind, wordId) => api.post(`/marks/${kind}/${wordId}`)

export const removeMark = (kind, wordId) => api.delete(`/marks/${kind}/${wordId}`)

export const clearWrongMarks = () => api.post('/marks/wrong/clear')

export const importWrongMarks = (ids) => api.post('/marks/import', { ids })

// PDF import
export const previewPdf = (file, onUploadProgress) =>
  api.post('/import/pdf/preview', file, {
    params: { file_name: file.name },
    headers: { 'Content-Type': 'application/pdf' },
    timeout: 120000,
    onUploadProgress
  })

export const commitPdf = (data) => api.post('/import/pdf/commit', data)
