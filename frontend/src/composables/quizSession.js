export const QUIZ_SESSION_KEY = 'vocab-hub-quiz-session-v1'

const VERSION = 1
const MODES = new Set(['mix', 'en2zh', 'zh2en'])

const isValidQuestion = (question) => {
  const validBase = (
    question &&
    typeof question === 'object' &&
    typeof question.id === 'string' &&
    question.id.length > 0 &&
    Array.isArray(question.options) &&
    question.options.length > 0 &&
    question.options.every(option => typeof option === 'string') &&
    Number.isInteger(question.answer_idx) &&
    question.answer_idx >= 0 &&
    question.answer_idx < question.options.length
  )
  if (!validBase) return false
  if (question.retry === undefined) return true
  if (typeof question.retry !== 'boolean') return false
  if (!question.retry) return question.retryNo === undefined || question.retryNo === 0
  return (
    Number.isInteger(question.retryNo) &&
    question.retryNo >= 1 &&
    question.retryNo <= 3 &&
    typeof question.originId === 'string' &&
    question.originId.length > 0
  )
}

const isValidSession = (session) => {
  if (!session || typeof session !== 'object' || session.version !== VERSION) return false
  if (!Array.isArray(session.questions) || !session.questions.length) return false
  if (!session.questions.every(isValidQuestion)) return false
  if (!Number.isInteger(session.currentIdx)) return false
  if (session.currentIdx < 0 || session.currentIdx >= session.questions.length) return false
  if (typeof session.answered !== 'boolean') return false

  const current = session.questions[session.currentIdx]
  if (session.answered) {
    if (!Number.isInteger(session.selectedIdx)) return false
    if (session.selectedIdx < 0 || session.selectedIdx >= current.options.length) return false
  } else if (session.selectedIdx !== -1) {
    return false
  }

  const originalQuestions = session.questions.filter(question => !question.retry)
  if (!originalQuestions.length) return false
  if (!Number.isInteger(session.correctCount)) return false
  if (session.correctCount < 0 || session.correctCount > originalQuestions.length) return false
  if (!Array.isArray(session.wrongQuestionIds)) return false

  const originalQuestionIds = new Set(originalQuestions.map(question => question.id))
  if (!session.wrongQuestionIds.every(id => typeof id === 'string' && originalQuestionIds.has(id))) return false
  if (!session.questions.every(question => !question.retry || originalQuestionIds.has(question.originId))) return false

  const answeredCount = session.currentIdx + (session.answered ? 1 : 0)
  const originalAnsweredCount = session.questions
    .slice(0, answeredCount)
    .filter(question => !question.retry).length
  if (session.correctCount + session.wrongQuestionIds.length !== originalAnsweredCount) return false

  return (
    MODES.has(session.mode) &&
    Number.isInteger(session.count) &&
    session.count >= 0 &&
    typeof session.excludeFamiliar === 'boolean' &&
    typeof session.onlyWrong === 'boolean' &&
    Array.isArray(session.sources) &&
    session.sources.every(source => typeof source === 'string')
  )
}

const removeSilently = () => {
  try {
    localStorage.removeItem(QUIZ_SESSION_KEY)
  } catch {
    /* 浏览器存储不可用时无需重复处理 */
  }
}

export const readQuizSession = () => {
  let raw
  try {
    raw = localStorage.getItem(QUIZ_SESSION_KEY)
  } catch {
    return { status: 'unavailable', session: null }
  }

  if (raw === null) return { status: 'empty', session: null }

  try {
    const session = JSON.parse(raw)
    if (!isValidSession(session)) {
      removeSilently()
      return { status: 'invalid', session: null }
    }
    return { status: 'valid', session }
  } catch {
    removeSilently()
    return { status: 'invalid', session: null }
  }
}

export const writeQuizSession = (session) => {
  try {
    localStorage.setItem(QUIZ_SESSION_KEY, JSON.stringify({ ...session, version: VERSION }))
    return true
  } catch {
    return false
  }
}

export const clearQuizSession = () => {
  try {
    localStorage.removeItem(QUIZ_SESSION_KEY)
    return true
  } catch {
    return false
  }
}
