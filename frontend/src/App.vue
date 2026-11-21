<template>
  <div class="app-shell">
    <header class="topbar">
      <div class="topbar-inner">
        <router-link to="/" class="logo">vocab-hub</router-link>
        <nav class="nav">
          <router-link to="/" class="nav-link" :class="{ active: $route.path === '/' }">单词学习</router-link>
          <router-link to="/dict" class="nav-link" :class="{ active: $route.path === '/dict' }">词典</router-link>
          <router-link v-if="isLoggedIn" to="/quiz" class="nav-link" :class="{ active: $route.path === '/quiz' }">翻译练习</router-link>
          <router-link v-if="isStudent" to="/assignments" class="nav-link" :class="{ active: $route.path.startsWith('/assignments') }">我的作业</router-link>
          <router-link v-if="isStudent" to="/schedule" class="nav-link" :class="{ active: $route.path === '/schedule' }">我的课表</router-link>
          <router-link v-if="isLoggedIn" to="/marks" class="nav-link" :class="{ active: $route.path === '/marks' }">复习本</router-link>
          <router-link v-if="isLoggedIn" to="/history" class="nav-link" :class="{ active: $route.path.startsWith('/history') }">练习历史</router-link>
          <router-link to="/files" class="nav-link" :class="{ active: $route.path === '/files' }">文件下载</router-link>
          <el-dropdown
            v-if="isAdmin"
            ref="manageDropdown"
            trigger="hover"
            :show-timeout="80"
            @command="onNavCommand"
          >
            <button class="nav-link nav-dropdown" :class="{ active: manageActive }" @click="openGroup(manageDropdown)">
              管理<span class="nav-caret">▾</span>
            </button>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item command="/vocab">词库管理</el-dropdown-item>
                <el-dropdown-item command="/teacher">教学管理</el-dropdown-item>
                <el-dropdown-item command="/logs">日志</el-dropdown-item>
                <el-dropdown-item command="/admin/accounts">后台管理</el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
          <el-dropdown
            v-else-if="isStaff"
            ref="teachingDropdown"
            trigger="hover"
            :show-timeout="80"
            @command="onNavCommand"
          >
            <button class="nav-link nav-dropdown" :class="{ active: teachingActive }" @click="openGroup(teachingDropdown)">
              教学<span class="nav-caret">▾</span>
            </button>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item command="/teacher">教学管理</el-dropdown-item>
                <el-dropdown-item command="/logs">日志</el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </nav>
        <div class="topbar-right">
          <el-dropdown v-if="isLoggedIn" trigger="click" @command="onUserCommand">
            <button class="user-chip">
              <span>{{ authState.user.username }}</span>
              <span v-if="isAdmin" class="role-tag">管理员</span>
              <span v-else-if="isTeacher" class="role-tag">教师</span>
            </button>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item command="password">修改密码</el-dropdown-item>
                <el-dropdown-item v-if="isStudent" command="schedule">我的课表</el-dropdown-item>
                <el-dropdown-item v-if="isStaff" command="teacher">教学管理</el-dropdown-item>
                <el-dropdown-item v-if="isStaff" command="logs">日志</el-dropdown-item>
                <el-dropdown-item v-if="isAdmin" command="admin">后台管理</el-dropdown-item>
                <el-dropdown-item command="logout" divided>退出登录</el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
          <router-link v-else to="/login" class="login-entry">登录</router-link>
          <div class="theme-switch">
            <button
              v-for="t in themes"
              :key="t.key"
              class="theme-dot"
              :class="{ active: theme === t.key }"
              :style="{ background: t.bg, borderColor: t.accent }"
              :title="t.name"
              @click="setTheme(t.key)"
            >
              <i :style="{ background: t.accent }"></i>
            </button>
          </div>
        </div>
      </div>
    </header>
    <main class="main">
      <router-view />
    </main>

    <el-dialog
      v-model="passwordDialog"
      :title="forcedPassword ? '请修改初始密码' : '修改密码'"
      width="420px"
      :close-on-click-modal="!forcedPassword"
      :close-on-press-escape="!forcedPassword"
      :show-close="!forcedPassword"
    >
      <el-form label-position="top" @submit.prevent>
        <el-form-item label="原密码">
          <el-input v-model="passwordForm.oldPassword" type="password" show-password autocomplete="current-password" />
        </el-form-item>
        <el-form-item label="新密码">
          <el-input v-model="passwordForm.newPassword" type="password" show-password autocomplete="new-password" />
        </el-form-item>
        <el-form-item label="确认新密码">
          <el-input v-model="passwordForm.confirmPassword" type="password" show-password autocomplete="new-password" />
        </el-form-item>
        <div class="password-hint">
          {{ forcedPassword ? '首次登录需先修改初始密码，修改后即可正常使用。' : '' }}
          8-64 个字符，至少包含字母和数字。
        </div>
      </el-form>
      <template #footer>
        <el-button v-if="!forcedPassword" @click="passwordDialog = false">取消</el-button>
        <el-button type="primary" :loading="passwordSaving" @click="submitPassword">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import {
  authState,
  isLoggedIn,
  isAdmin,
  isTeacher,
  isStaff,
  mustChangePassword,
  fetchMe,
  logoutUser,
  changeOwnPassword
} from './composables/auth'

const router = useRouter()
const route = useRoute()

// Hover opens the group on desktop; the click handler covers touch and keyboard.
const manageDropdown = ref(null)
const teachingDropdown = ref(null)
const openGroup = (dropdown) => dropdown.value?.handleOpen?.()

const inGroup = (paths) =>
  paths.some((path) => route.path === path || route.path.startsWith(path + '/'))
const manageActive = computed(
  () => isAdmin.value && inGroup(['/vocab', '/teacher', '/logs', '/admin'])
)
const teachingActive = computed(
  () => !isAdmin.value && isStaff.value && inGroup(['/teacher', '/logs'])
)

const onNavCommand = (path) => {
  if (path && path !== route.path) router.push(path)
}

const themes = [
  { key: 'paper', name: '暖纸', bg: '#f6f2ea', accent: '#c04822' },
  { key: 'light', name: '纯白', bg: '#ffffff', accent: '#e67e22' },
  { key: 'night', name: '夜间', bg: '#14161b', accent: '#f0904a' }
]

const saved = (() => {
  try {
    return localStorage.getItem('vocab-hub-theme')
  } catch {
    return null
  }
})()

const theme = ref(themes.some(t => t.key === saved) ? saved : 'paper')
document.documentElement.dataset.theme = theme.value

const setTheme = (key) => {
  theme.value = key
  document.documentElement.dataset.theme = key
  try {
    localStorage.setItem('vocab-hub-theme', key)
  } catch {
    /* ignore */
  }
}

const passwordDialog = ref(false)
const passwordSaving = ref(false)
const passwordForm = ref({ oldPassword: '', newPassword: '', confirmPassword: '' })
const forcedPassword = computed(() => mustChangePassword.value)
const isStudent = computed(() => authState.user?.role === 'student')

watch(
  mustChangePassword,
  (forced) => {
    if (forced) {
      passwordForm.value = { oldPassword: '', newPassword: '', confirmPassword: '' }
      passwordDialog.value = true
    }
  },
  { immediate: true }
)

const onUserCommand = async (command) => {
  if (command === 'password') {
    passwordForm.value = { oldPassword: '', newPassword: '', confirmPassword: '' }
    passwordDialog.value = true
    return
  }
  if (command === 'admin') {
    router.push('/admin/accounts')
    return
  }
  if (command === 'logs') {
    router.push('/logs')
    return
  }
  if (command === 'teacher') {
    router.push('/teacher')
    return
  }
  if (command === 'schedule') {
    router.push('/schedule')
    return
  }
  if (command === 'logout') {
    await logoutUser()
    router.push('/login')
    ElMessage.success('已退出登录')
  }
}

const submitPassword = async () => {
  const form = passwordForm.value
  if (!form.oldPassword) {
    ElMessage.warning('请输入原密码')
    return
  }
  if (form.newPassword.length < 8 || form.newPassword.length > 64) {
    ElMessage.warning('新密码长度需为 8-64 个字符')
    return
  }
  if (!/[A-Za-z]/.test(form.newPassword) || !/\d/.test(form.newPassword)) {
    ElMessage.warning('新密码需同时包含字母和数字')
    return
  }
  if (form.newPassword !== form.confirmPassword) {
    ElMessage.warning('两次输入的新密码不一致')
    return
  }
  if (form.newPassword === form.oldPassword) {
    ElMessage.warning('新密码不能与原密码相同')
    return
  }
  passwordSaving.value = true
  try {
    await changeOwnPassword(form.oldPassword, form.newPassword)
    authState.user = { ...authState.user, must_change_password: false, password_changed_at: '刚刚' }
    passwordDialog.value = false
    ElMessage.success('密码已修改，其他设备需要重新登录')
  } catch (error) {
    ElMessage.error(error?.response?.data?.detail || '修改密码失败')
  } finally {
    passwordSaving.value = false
  }
}

onMounted(() => {
  if (!authState.ready) fetchMe()
})
</script>

<style>
:root[data-theme='paper'] {
  color-scheme: light;
  --bg: #f6f2ea;
  --page-bg:
    radial-gradient(circle at 8% 4%, rgba(62, 107, 158, 0.08), transparent 34%),
    radial-gradient(circle at 92% 12%, rgba(192, 72, 34, 0.07), transparent 30%),
    #f6f2ea;
  --card: #fffdf8;
  --ink: #1a1a1a;
  --zh: #333333;
  --muted: #8b8578;
  --accent: #c04822;
  --accent-2: #2b3a5a;
  --accent-soft: rgba(192, 72, 34, 0.09);
  --soft: #e8e4dd;
  --edge: #d7cfc2;
  --hover: rgba(32, 36, 45, 0.045);
  --header-bg: rgba(246, 242, 234, 0.86);
  --shadow: 0 14px 40px -18px rgba(32, 36, 45, 0.35);
  --shadow-soft: 0 1px 2px rgba(32, 36, 45, 0.05);
}

:root[data-theme='light'] {
  color-scheme: light;
  --bg: #f5f6f8;
  --page-bg:
    radial-gradient(circle at 10% 0%, rgba(230, 126, 34, 0.06), transparent 32%),
    radial-gradient(circle at 90% 8%, rgba(79, 107, 237, 0.06), transparent 30%),
    #f5f6f8;
  --card: #ffffff;
  --ink: #1f2430;
  --zh: #3a4152;
  --muted: #8a90a0;
  --accent: #e67e22;
  --accent-2: #4f6bed;
  --accent-soft: rgba(230, 126, 34, 0.12);
  --soft: #e6e8ee;
  --edge: #d3d8e3;
  --hover: rgba(31, 41, 64, 0.045);
  --header-bg: rgba(255, 255, 255, 0.86);
  --shadow: 0 14px 36px -20px rgba(31, 41, 64, 0.28);
  --shadow-soft: 0 1px 2px rgba(16, 24, 40, 0.05);
}

:root[data-theme='night'] {
  color-scheme: dark;
  --bg: #14161b;
  --page-bg:
    radial-gradient(circle at 8% 2%, rgba(240, 144, 74, 0.07), transparent 34%),
    radial-gradient(circle at 94% 10%, rgba(110, 140, 255, 0.07), transparent 30%),
    #14161b;
  --card: #1d2128;
  --ink: #e9eaee;
  --zh: #c8cbd4;
  --muted: #8c919e;
  --accent: #f0904a;
  --accent-2: #9db0ff;
  --accent-soft: rgba(240, 144, 74, 0.14);
  --soft: #2b303a;
  --edge: #3a4150;
  --hover: rgba(255, 255, 255, 0.05);
  --header-bg: rgba(20, 22, 27, 0.88);
  --shadow: 0 16px 40px -20px rgba(0, 0, 0, 0.75);
  --shadow-soft: 0 1px 2px rgba(0, 0, 0, 0.4);
}

/* Element Plus tokens follow the active theme so every control looks the same */
:root {
  --el-color-primary: var(--accent);
  --el-color-primary-light-3: var(--accent);
  --el-color-primary-light-5: var(--accent-soft);
  --el-color-primary-light-7: var(--accent-soft);
  --el-color-primary-light-8: var(--accent-soft);
  --el-color-primary-light-9: var(--accent-soft);
  --el-color-primary-dark-2: var(--accent);
  --el-bg-color: var(--card);
  --el-bg-color-overlay: var(--card);
  --el-bg-color-page: var(--bg);
  --el-text-color-primary: var(--ink);
  --el-text-color-regular: var(--zh);
  --el-text-color-secondary: var(--muted);
  --el-text-color-placeholder: var(--muted);
  --el-border-color: var(--soft);
  --el-border-color-light: var(--soft);
  --el-border-color-lighter: var(--soft);
  --el-border-color-extra-light: var(--soft);
  --el-fill-color-blank: var(--card);
  --el-fill-color-light: var(--hover);
  --el-fill-color: var(--hover);
  --el-mask-color: rgba(24, 26, 32, 0.45);
  --el-border-radius-base: 10px;
  --el-border-radius-small: 8px;
  --el-box-shadow-light: var(--shadow);
}

* {
  box-sizing: border-box;
}

body {
  margin: 0;
  font-family: 'Segoe UI', 'Microsoft YaHei', 'PingFang SC', 'Noto Sans SC', -apple-system, sans-serif;
  -webkit-font-smoothing: antialiased;
  color: var(--ink);
  background: var(--bg);
}

.app-shell {
  min-height: 100vh;
  background: var(--page-bg);
  color: var(--ink);
  transition: background 0.2s ease, color 0.2s ease;
}

.topbar {
  position: sticky;
  top: 0;
  z-index: 50;
  background: var(--header-bg);
  backdrop-filter: blur(10px);
  border-bottom: 1px solid var(--soft);
}

.topbar-inner {
  max-width: 1100px;
  margin: 0 auto;
  height: 56px;
  padding: 0 20px;
  display: flex;
  align-items: center;
  gap: 26px;
}

.logo {
  font-size: 17px;
  font-weight: 800;
  letter-spacing: -0.02em;
  color: var(--ink);
  text-decoration: none;
}

.nav {
  display: flex;
  gap: 4px;
}

.nav-link {
  padding: 7px 13px;
  border-radius: 999px;
  font-size: 13.5px;
  color: var(--muted);
  text-decoration: none;
  transition: 0.16s;
}

.nav-link:hover {
  color: var(--ink);
  background: var(--hover);
}

.nav-link.active {
  color: var(--accent);
  background: var(--accent-soft);
  font-weight: 600;
}

.nav-dropdown {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  border: none;
  background: transparent;
  font-family: inherit;
  cursor: pointer;
}

.nav-caret {
  font-size: 9px;
  opacity: 0.75;
}

.topbar-right {
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 12px;
}

.user-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 12px;
  border: 1px solid var(--soft);
  border-radius: 999px;
  background: var(--card);
  color: var(--ink);
  font-size: 12.5px;
  font-weight: 600;
  cursor: pointer;
  font-family: inherit;
}

.user-chip:hover {
  border-color: var(--accent);
  color: var(--accent);
}

.role-tag {
  padding: 1px 6px;
  border-radius: 999px;
  background: var(--accent-soft);
  color: var(--accent);
  font-size: 10px;
  font-weight: 700;
}

.login-entry {
  padding: 6px 14px;
  border-radius: 999px;
  background: var(--accent);
  color: #fff;
  font-size: 12.5px;
  font-weight: 700;
  text-decoration: none;
}

.login-entry:hover {
  opacity: 0.9;
}

.password-hint {
  color: var(--muted);
  font-size: 12px;
}

.theme-switch {
  display: flex;
  gap: 9px;
}

.theme-dot {
  width: 22px;
  height: 22px;
  padding: 0;
  border-radius: 50%;
  border: 1.5px solid var(--soft);
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
  transition: 0.16s;
}

.theme-dot i {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  display: block;
}

.theme-dot:hover {
  transform: scale(1.1);
}

.theme-dot.active {
  box-shadow: 0 0 0 2px var(--accent);
}

.main {
  padding: 0;
}

/* Element Plus dark-theme adjustments */
[data-theme='night'] .el-card {
  background: var(--card);
  border-color: var(--soft);
  color: var(--ink);
}

[data-theme='night'] .el-input__wrapper,
[data-theme='night'] .el-select__wrapper {
  background-color: #22262e;
  box-shadow: 0 0 0 1px var(--soft) inset;
}

[data-theme='night'] .el-input__inner,
[data-theme='night'] .el-select__placeholder {
  color: var(--ink);
}

[data-theme='night'] .el-form-item__label,
[data-theme='night'] .el-radio__label,
[data-theme='night'] .el-checkbox__label {
  color: var(--zh);
}

[data-theme='night'] .el-radio-button__inner {
  background: #22262e;
  border-color: var(--soft);
  color: var(--zh);
}

[data-theme='night'] .el-table,
[data-theme='night'] .el-table tr,
[data-theme='night'] .el-table th.el-table__cell,
[data-theme='night'] .el-table td.el-table__cell {
  background: var(--card);
  color: var(--ink);
  border-color: var(--soft);
}

[data-theme='night'] .el-table--enable-row-hover .el-table__body tr:hover > td.el-table__cell {
  background: #242932;
}

[data-theme='night'] .el-pagination {
  --el-text-color-primary: var(--zh);
  --el-text-color-regular: var(--muted);
}

/* ---------------- unified controls ---------------- */

button:focus {
  outline: none;
}

button:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}

/* pill shaped select used by every filter bar */
.filter-select {
  width: 220px;
  flex: 0 0 auto;
}

.filter-select.wide {
  width: 100%;
  flex: 1 1 auto;
}

.filter-select .el-select__wrapper {
  min-height: 40px;
  padding: 0 14px;
  border-radius: 999px;
  background: var(--card);
  box-shadow: inset 0 0 0 1px var(--soft);
  font-size: 12.5px;
  transition: 0.16s;
}

.filter-select .el-select__wrapper:hover {
  box-shadow: inset 0 0 0 1px var(--edge);
}

.filter-select .el-select__wrapper.is-focused,
.filter-select .el-select__wrapper.is-focus {
  box-shadow: inset 0 0 0 1.5px var(--accent);
}

.filter-select .el-select__placeholder {
  color: var(--muted);
}

.filter-select .el-select__selected-item {
  color: var(--ink);
}

.filter-select .el-tag {
  max-width: 150px;
  border: none;
  border-radius: 999px;
  background: var(--accent-soft);
  color: var(--accent);
  font-size: 11px;
  font-weight: 600;
}

.filter-select .el-tag .el-tag__close {
  color: var(--accent);
}

.filter-select .el-tag .el-tag__close:hover {
  background: var(--accent);
  color: #fff;
}

/* select dropdown panel */
.el-popper.is-light {
  background: var(--card);
  border: 1px solid var(--soft);
  border-radius: 14px;
  box-shadow: var(--shadow);
}

.el-popper.is-light .el-popper__arrow::before {
  background: var(--card);
  border-color: var(--soft);
}

.el-select-dropdown__list {
  padding: 5px;
}

.el-select-dropdown__item {
  height: 32px;
  line-height: 32px;
  margin: 1px 0;
  padding: 0 10px;
  border-radius: 8px;
  color: var(--zh);
  font-size: 12.5px;
}

.el-select-dropdown__item.is-hovering {
  background: var(--hover);
  color: var(--ink);
}

.el-select-dropdown__item.is-selected {
  background: var(--accent-soft);
  color: var(--accent);
  font-weight: 700;
}

/* dialogs */
.el-dialog {
  --el-dialog-bg-color: var(--card);
  background: var(--card);
  border: 1px solid var(--soft);
  border-radius: 16px;
  box-shadow: var(--shadow);
}

.el-dialog__title {
  color: var(--ink);
  font-size: 16px;
  font-weight: 700;
}

.el-dialog__headerbtn {
  top: 14px;
  right: 14px;
}

.el-dialog__headerbtn .el-dialog__close {
  color: var(--muted);
}

.el-dialog__headerbtn:hover .el-dialog__close {
  color: var(--accent);
}

.el-dialog__body {
  color: var(--zh);
}

/* message box */
.el-message-box {
  background: var(--card);
  border: 1px solid var(--soft);
  border-radius: 16px;
  padding: 20px;
  box-shadow: var(--shadow);
}

.el-message-box__title {
  color: var(--ink);
  font-size: 15px;
  font-weight: 700;
}

.el-message-box__message {
  color: var(--zh);
}

.el-message-box__btns {
  padding-top: 14px;
}

.el-message-box__btns .el-button {
  border-radius: 999px;
  font-weight: 600;
}

/* toasts */
.el-message {
  padding: 10px 18px;
  border: 1px solid var(--soft);
  border-radius: 999px;
  background: var(--card);
  box-shadow: var(--shadow);
}

.el-message .el-message__content {
  color: var(--ink);
  font-size: 13px;
}

/* pagination */
.el-pagination {
  --el-pagination-button-bg-color: transparent;
  --el-pagination-hover-color: var(--accent);
  gap: 2px;
}

.el-pagination .el-pager li {
  min-width: 30px;
  height: 30px;
  line-height: 30px;
  border-radius: 8px;
  color: var(--zh);
  font-size: 12.5px;
  font-weight: 600;
}

.el-pagination .el-pager li:hover {
  background: var(--hover);
  color: var(--accent);
}

.el-pagination .el-pager li.is-active {
  background: var(--accent);
  color: #fff;
}

.el-pagination button {
  min-width: 30px;
  height: 30px;
  border-radius: 8px;
  background: transparent;
  color: var(--zh);
}

.el-pagination button:hover:not(:disabled) {
  background: var(--hover);
  color: var(--accent);
}

.el-pagination .el-select .el-select__wrapper {
  min-height: 30px;
  border-radius: 999px;
  box-shadow: inset 0 0 0 1px var(--soft);
  font-size: 12px;
}

/* ---------- mobile layout ---------- */
@media (max-width: 720px) {
  .topbar-inner {
    height: auto;
    padding: 10px 14px 6px;
    flex-wrap: wrap;
    gap: 0;
    row-gap: 6px;
  }

  .logo {
    font-size: 15px;
    white-space: nowrap;
  }

  .nav {
    order: 3;
    width: 100%;
    overflow-x: auto;
    gap: 2px;
    padding-bottom: 4px;
    scrollbar-width: none;
    -webkit-overflow-scrolling: touch;
  }

  .nav::-webkit-scrollbar {
    display: none;
  }

  .nav-link {
    flex: 0 0 auto;
    white-space: nowrap;
    font-size: 12.5px;
    padding: 5px 9px;
  }

  .theme-switch {
    gap: 7px;
  }

  .topbar-right {
    gap: 8px;
  }

  .theme-dot {
    width: 20px;
    height: 20px;
  }

  .el-dialog {
    width: 93vw !important;
    max-width: 93vw;
    margin: 4vh auto 24px !important;
    border-radius: 14px;
  }

  .el-dialog__header,
  .el-dialog__footer {
    padding-left: 16px;
    padding-right: 16px;
  }

  .el-dialog__body {
    max-height: 76vh;
    overflow-y: auto;
    padding-left: 16px;
    padding-right: 16px;
  }

  .el-message-box {
    --el-messagebox-width: 88vw;
    max-width: 88vw;
    padding: 16px;
  }

  .el-message {
    max-width: 86vw;
  }

  .el-pagination {
    justify-content: center;
    flex-wrap: wrap;
    row-gap: 6px;
  }

  .el-pagination__total {
    display: none;
  }

  .el-pagination .el-select {
    width: 96px !important;
  }
}
</style>
