import { reactive, computed } from 'vue'
import {
  login as apiLogin,
  logout as apiLogout,
  getMe,
  changePassword as apiChangePassword
} from '../api'
import { clearLegacyQuizSessions } from './quizSession'

export const authState = reactive({
  user: null,
  ready: false
})

export const isLoggedIn = computed(() => !!authState.user)
export const isAdmin = computed(() => authState.user?.role === 'admin')
export const isTeacher = computed(() => authState.user?.role === 'teacher')
export const isStaff = computed(() => ['admin', 'teacher'].includes(authState.user?.role))
export const mustChangePassword = computed(() => !!authState.user?.must_change_password)

export const fetchMe = async () => {
  try {
    const { data } = await getMe()
    authState.user = data
  } catch {
    authState.user = null
  } finally {
    authState.ready = true
  }
  if (authState.user) clearLegacyQuizSessions()
  return authState.user
}

export const loginUser = async (username, password) => {
  const { data } = await apiLogin(username, password)
  authState.user = data
  authState.ready = true
  clearLegacyQuizSessions()
  return data
}

export const logoutUser = async () => {
  try {
    await apiLogout()
  } finally {
    authState.user = null
  }
}

export const changeOwnPassword = (oldPassword, newPassword) =>
  apiChangePassword(oldPassword, newPassword)
