// Practice progress is now stored on the server. This module only removes
// snapshots written by older versions of the app.
export const QUIZ_SESSION_KEY = 'vocab-hub-quiz-session-v1'

export const clearLegacyQuizSessions = () => {
  try {
    const keys = []
    for (let i = 0; i < localStorage.length; i += 1) {
      const key = localStorage.key(i)
      if (key && key.startsWith(QUIZ_SESSION_KEY)) keys.push(key)
    }
    keys.forEach(key => localStorage.removeItem(key))
    return true
  } catch {
    return false
  }
}
