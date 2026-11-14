import { createRouter, createWebHistory } from 'vue-router'

const routes = [
  { path: '/', name: 'word-search', component: () => import('../views/WordSearch.vue') },
  { path: '/quiz', name: 'quiz', component: () => import('../views/Quiz.vue') },
  { path: '/marks', name: 'marks', component: () => import('../views/Marks.vue') },
  { path: '/files', name: 'files', component: () => import('../views/Files.vue') },
  { path: '/admin', name: 'admin', component: () => import('../views/Admin.vue') }
]

const router = createRouter({
  history: createWebHistory(),
  routes
})

export default router
