import { createRouter, createWebHistory } from 'vue-router'
import { authState, fetchMe } from '../composables/auth'

const routes = [
  { path: '/', name: 'word-search', component: () => import('../views/WordSearch.vue') },
  { path: '/dict', name: 'dict', component: () => import('../views/Dictionary.vue') },
  { path: '/login', name: 'login', component: () => import('../views/Login.vue') },
  { path: '/quiz', name: 'quiz', component: () => import('../views/Quiz.vue'), meta: { requiresAuth: true } },
  { path: '/marks', name: 'marks', component: () => import('../views/Marks.vue'), meta: { requiresAuth: true } },
  { path: '/history', name: 'history', component: () => import('../views/History.vue'), meta: { requiresAuth: true } },
  { path: '/history/:id', name: 'history-detail', component: () => import('../views/HistoryDetail.vue'), meta: { requiresAuth: true } },
  { path: '/assignments', name: 'assignments', component: () => import('../views/Assignments.vue'), meta: { requiresAuth: true } },
  { path: '/files', name: 'files', component: () => import('../views/Files.vue') },
  { path: '/teacher', name: 'teacher', component: () => import('../views/Teacher.vue'), meta: { requiresAuth: true, requiresStaff: true } },
  { path: '/teacher/schedule', name: 'teacher-schedule', component: () => import('../views/Schedule.vue'), meta: { requiresAuth: true, requiresStaff: true } },
  { path: '/teacher/audit', redirect: '/logs' },
  { path: '/logs', name: 'logs', component: () => import('../views/Logs.vue'), meta: { requiresAuth: true, requiresStaff: true } },
  { path: '/schedule', name: 'my-schedule', component: () => import('../views/StudentSchedule.vue'), meta: { requiresAuth: true, requiresStudent: true } },
  { path: '/vocab', name: 'vocab', component: () => import('../views/Admin.vue'), meta: { requiresAuth: true, requiresAdmin: true } },
  { path: '/admin', redirect: '/vocab' },
  { path: '/admin/accounts', name: 'admin-accounts', component: () => import('../views/AdminAccounts.vue'), meta: { requiresAuth: true, requiresAdmin: true } },
  { path: '/admin/settings', name: 'admin-settings', component: () => import('../views/Settings.vue'), meta: { requiresAuth: true, requiresAdmin: true } }
]

const router = createRouter({
  history: createWebHistory(),
  routes
})

router.beforeEach(async (to) => {
  if (!authState.ready) await fetchMe()

  if (to.name === 'login') {
    return authState.user ? '/' : true
  }
  if (to.meta.requiresAuth && !authState.user) {
    return { path: '/login', query: { redirect: to.fullPath } }
  }
  if (to.meta.requiresAdmin && authState.user?.role !== 'admin') {
    return '/'
  }
  if (to.meta.requiresStaff && !['admin', 'teacher'].includes(authState.user?.role)) {
    return '/'
  }
  if (to.meta.requiresStudent && authState.user?.role !== 'student') {
    return '/'
  }
  return true
})

export default router
