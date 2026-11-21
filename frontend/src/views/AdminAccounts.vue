<template>
  <div class="page">
    <AdminTabs />
    <header class="head">
      <div>
        <div class="kicker">ADMIN · ACCOUNTS</div>
        <h1>账号管理</h1>
        <div class="muted">管理员可创建学生、教师与管理员账号，初始密码统一为 123456</div>
      </div>
      <div class="head-actions">
        <label class="deleted-toggle">
          <input v-model="includeDeleted" type="checkbox" @change="loadAccounts" />
          显示已删除
        </label>
        <button class="btn primary" @click="openAccountCreate">+ 新建账号</button>
      </div>
    </header>

    <section class="panel">
      <div class="panel-head">
        <h2>账号列表</h2>
      </div>
      <div v-if="accountsLoading" class="account-empty">加载中…</div>
      <div v-else-if="!accounts.length" class="account-empty">暂无账号</div>
      <div v-else class="account-list">
        <div
          v-for="account in accounts"
          :key="account.id"
          class="account-row"
          :class="{ deleted: account.deleted_at }"
        >
          <div class="account-name">
            {{ account.username }}
            <span v-if="account.role === 'admin'" class="role">管理员</span>
            <span v-else-if="account.role === 'teacher'" class="role">教师</span>
            <span v-else class="role">学生</span>
            <span v-if="account.deleted_at" class="role deleted-role">已删除</span>
          </div>
          <div class="account-meta">
            创建 {{ account.created_at || '—' }} · 最近登录 {{ account.last_login_at || '—' }} ·
            {{ account.password_changed_at ? '已修改密码' : '仍为初始密码' }}
          </div>
          <button
            v-if="!account.deleted_at && account.id !== authState.user?.id"
            class="mini danger"
            @click="removeAccount(account)"
          >删除</button>
        </div>
      </div>
    </section>

    <el-dialog v-model="accountDialog" title="新建账号" width="420px">
      <el-form label-position="top">
        <el-form-item label="用户名">
          <el-input v-model="accountForm.username" maxlength="32" placeholder="2-32 个字符" />
        </el-form-item>
        <el-form-item label="角色">
          <el-select v-model="accountForm.role" style="width: 100%">
            <el-option label="学生" value="student" />
            <el-option label="教师" value="teacher" />
            <el-option label="管理员" value="admin" />
          </el-select>
        </el-form-item>
        <div class="fill-hint">
          创建后初始密码为 123456；学生与教师首次登录时必须先修改密码。
        </div>
      </el-form>
      <template #footer>
        <div class="form-actions">
          <button class="btn ghost" @click="accountDialog = false">取消</button>
          <button class="btn primary" :disabled="accountSaving" @click="submitAccount">
            {{ accountSaving ? '创建中…' : '创建' }}
          </button>
        </div>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, reactive, onMounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { getAdminUsers, createAdminUser, deleteAdminUser } from '../api'
import { authState } from '../composables/auth'
import AdminTabs from '../components/AdminTabs.vue'

const accounts = ref([])
const accountsLoading = ref(false)
const includeDeleted = ref(false)
const accountDialog = ref(false)
const accountSaving = ref(false)
const accountForm = reactive({ username: '', role: 'student' })

const loadAccounts = async () => {
  accountsLoading.value = true
  try {
    const { data } = await getAdminUsers(includeDeleted.value)
    accounts.value = data.items || []
  } catch (error) {
    ElMessage.error(error?.response?.data?.detail || '加载账号失败')
  } finally {
    accountsLoading.value = false
  }
}

const openAccountCreate = () => {
  accountForm.username = ''
  accountForm.role = 'student'
  accountDialog.value = true
}

const submitAccount = async () => {
  const username = accountForm.username.trim()
  if (username.length < 2 || username.length > 32) {
    ElMessage.warning('用户名长度需为 2-32 个字符')
    return
  }
  accountSaving.value = true
  try {
    await createAdminUser({ username, role: accountForm.role })
    accountDialog.value = false
    ElMessage.success(`账号 ${username} 已创建，初始密码 123456`)
    loadAccounts()
  } catch (error) {
    ElMessage.error(error?.response?.data?.detail || '创建账号失败')
  } finally {
    accountSaving.value = false
  }
}

const removeAccount = async (account) => {
  try {
    await ElMessageBox.confirm(
      `确定删除账号「${account.username}」吗？删除为逻辑删除，学习数据会保留但该账号无法再登录。`,
      '删除账号',
      { confirmButtonText: '删除', cancelButtonText: '取消', type: 'warning' }
    )
  } catch {
    return
  }
  try {
    await deleteAdminUser(account.id)
    ElMessage.success('账号已删除')
    loadAccounts()
  } catch (error) {
    ElMessage.error(error?.response?.data?.detail || '删除账号失败')
  }
}

onMounted(loadAccounts)
</script>

<style scoped>
.page {
  max-width: 880px;
  margin: 0 auto;
  padding: 32px 18px 80px;
}

.head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 20px;
  margin-bottom: 18px;
}

.head-actions {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}

.kicker {
  font-size: 11px;
  letter-spacing: 0.22em;
  color: var(--accent);
  font-weight: 700;
}

h1 {
  margin: 8px 0 6px;
  font-size: 26px;
  letter-spacing: -0.02em;
  color: var(--ink);
}

.muted {
  color: var(--muted);
  font-size: 12.5px;
  line-height: 1.6;
}

.panel {
  padding: 20px 22px;
  background: var(--card);
  border: 1px solid var(--soft);
  border-radius: 14px;
  box-shadow: var(--shadow-soft);
}

.panel-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding-bottom: 14px;
  margin-bottom: 14px;
  border-bottom: 1px solid var(--soft);
}

.panel-head h2 {
  margin: 0;
  font-size: 16px;
  color: var(--ink);
}

.deleted-toggle {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  color: var(--muted);
  font-size: 12px;
  cursor: pointer;
}

.account-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.account-row {
  display: flex;
  align-items: center;
  gap: 14px;
  padding: 10px 12px;
  border: 1px solid var(--soft);
  border-radius: 10px;
}

.account-row.deleted {
  opacity: 0.6;
}

.account-name {
  flex: 1;
  display: flex;
  align-items: center;
  gap: 7px;
  font-size: 13px;
  font-weight: 700;
  color: var(--ink);
}

.role {
  padding: 1px 7px;
  border-radius: 999px;
  background: var(--accent-soft);
  color: var(--accent);
  font-size: 10.5px;
  font-weight: 700;
}

.deleted-role {
  background: var(--hover);
  color: var(--muted);
}

.account-meta {
  flex: 1.4;
  color: var(--muted);
  font-size: 11.5px;
}

.account-empty {
  padding: 18px;
  text-align: center;
  color: var(--muted);
  font-size: 12.5px;
}

.fill-hint {
  color: var(--muted);
  font-size: 12px;
  line-height: 1.7;
}

@media (max-width: 720px) {
  .head {
    flex-direction: column;
    align-items: flex-start;
  }

  .account-row {
    flex-direction: column;
    align-items: flex-start;
    gap: 8px;
  }

  .account-meta {
    flex: none;
  }
}
</style>
