<template>
  <div class="login-page">
    <section class="login-card">
      <div class="kicker">SIGN IN</div>
      <h1>登录 vocab-hub</h1>
      <p class="hint">账号由管理员创建，初始密码请向管理员获取。</p>

      <el-form label-position="top" @submit.prevent="submit">
        <el-form-item label="用户名">
          <el-input
            v-model="username"
            size="large"
            autocomplete="username"
            placeholder="请输入用户名"
            @keyup.enter="submit"
          />
        </el-form-item>
        <el-form-item label="密码">
          <el-input
            v-model="password"
            type="password"
            show-password
            size="large"
            autocomplete="current-password"
            placeholder="请输入密码"
            @keyup.enter="submit"
          />
        </el-form-item>
        <button class="submit" type="button" :disabled="loading" @click="submit">
          {{ loading ? '登录中…' : '登录' }}
        </button>
      </el-form>

      <div class="footnote">
        还没有账号？请联系管理员在“词库管理 → 账号管理”中创建。
      </div>
    </section>
  </div>
</template>

<script setup>
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { loginUser } from '../composables/auth'

const router = useRouter()
const route = useRoute()

const username = ref('')
const password = ref('')
const loading = ref(false)

const submit = async () => {
  if (loading.value) return
  if (!username.value.trim() || !password.value) {
    ElMessage.warning('请输入用户名和密码')
    return
  }
  loading.value = true
  try {
    await loginUser(username.value.trim(), password.value)
    const redirect = typeof route.query.redirect === 'string' ? route.query.redirect : '/'
    router.replace(redirect.startsWith('/') ? redirect : '/')
  } catch (error) {
    ElMessage.error(error?.response?.data?.detail || '登录失败')
  } finally {
    loading.value = false
  }
}
</script>

<style scoped>
.login-page {
  min-height: calc(100vh - 56px);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 32px 18px 80px;
}

.login-card {
  width: 100%;
  max-width: 400px;
  padding: 32px 30px 26px;
  border: 1px solid var(--soft);
  border-radius: 18px;
  background: var(--card);
  box-shadow: var(--shadow);
}

.kicker {
  font-size: 11px;
  letter-spacing: 0.22em;
  color: var(--accent);
  font-weight: 700;
}

h1 {
  margin: 8px 0 6px;
  font-size: 24px;
  letter-spacing: -0.02em;
  color: var(--ink);
}

.hint {
  margin: 0 0 22px;
  color: var(--muted);
  font-size: 12.5px;
  line-height: 1.7;
}

.submit {
  width: 100%;
  margin-top: 4px;
  padding: 12px 18px;
  border: none;
  border-radius: 999px;
  background: var(--accent);
  color: #fff;
  font-size: 14px;
  font-weight: 700;
  font-family: inherit;
  cursor: pointer;
}

.submit:disabled {
  opacity: 0.6;
  cursor: default;
}

.footnote {
  margin-top: 18px;
  padding-top: 16px;
  border-top: 1px solid var(--soft);
  color: var(--muted);
  font-size: 12px;
  line-height: 1.7;
}
</style>
