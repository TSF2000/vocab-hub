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
  { path: '/files', name: 'files', component: () => import('../views/Files.vue') },
  { path: '/admin', name: 'admin', component: () => import('../views/Admin.vue'), meta: { requiresAuth: true, requiresAdmin: true } }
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
  return true
})

export default router
