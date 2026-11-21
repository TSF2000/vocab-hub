<template>
  <div class="page">
    <header class="head">
      <div>
        <div class="kicker">AUDIT · LOGS</div>
        <h1>日志</h1>
        <div class="muted">
          操作留痕、登录记录与游客访问，只追加不修改
        </div>
      </div>
      <div v-if="isAdmin && tab === 'audit'" class="head-actions">
        <button class="btn ghost" :disabled="exporting" @click="exportCsv">
          {{ exporting ? '导出中…' : '导出 CSV' }}
        </button>
      </div>
    </header>

    <section class="panel">
      <div class="tabs">
        <button class="mini" :class="{ active: tab === 'audit' }" @click="switchTab('audit')">操作日志</button>
        <button v-if="isAdmin" class="mini" :class="{ active: tab === 'login' }" @click="switchTab('login')">登录日志</button>
        <button v-if="isAdmin" class="mini" :class="{ active: tab === 'guest' }" @click="switchTab('guest')">访客日志</button>
      </div>

      <div class="filters">
        <el-date-picker
          v-model="filters.range"
          type="daterange"
          value-format="YYYY-MM-DD"
          start-placeholder="开始日期"
          end-placeholder="结束日期"
          :clearable="false"
          class="range-picker"
          @change="reload"
        />
        <template v-if="tab === 'audit'">
          <el-select
            v-if="isAdmin"
            v-model="filters.action"
            clearable
            filterable
            placeholder="全部动作"
            class="filter-select"
            @change="reload"
          >
            <el-option
              v-for="item in actions"
              :key="item.action"
              :label="actionLabel(item.action)"
              :value="item.action"
            />
          </el-select>
          <el-input
            v-else
            v-model="filters.action"
            clearable
            placeholder="动作，如 lesson.create"
            class="filter-select"
            @change="reload"
          />
          <el-select
            v-model="filters.student_id"
            clearable
            filterable
            placeholder="全部学生"
            class="filter-select"
            @change="reload"
          >
            <el-option
              v-for="student in students"
              :key="student.id"
              :label="student.display_name || student.username"
              :value="student.id"
            />
          </el-select>
        </template>
        <template v-else-if="tab === 'login'">
          <el-input
            v-model="filters.username"
            clearable
            placeholder="用户名"
            class="filter-select"
            @change="reload"
          />
          <el-select
            v-model="filters.success"
            placeholder="全部结果"
            class="filter-select"
            @change="reload"
          >
            <el-option value="" label="全部结果" />
            <el-option value="true" label="成功" />
            <el-option value="false" label="失败" />
          </el-select>
        </template>
        <template v-else>
          <el-select
            v-model="filters.route"
            clearable
            filterable
            placeholder="全部路由"
            class="filter-select"
            @change="reload"
          >
            <el-option v-for="key in routes" :key="key" :label="routeLabel(key)" :value="key" />
          </el-select>
          <el-select
            v-model="filters.status"
            clearable
            placeholder="全部状态"
            class="filter-select"
            @change="reload"
          >
            <el-option v-for="code in statusOptions" :key="code" :label="String(code)" :value="code" />
          </el-select>
          <el-select
            v-model="filters.device"
            clearable
            placeholder="全部设备"
            class="filter-select"
            @change="reload"
          >
            <el-option v-for="item in deviceOptions" :key="item.value" :label="item.label" :value="item.value" />
          </el-select>
          <el-checkbox v-model="filters.include_bots" class="bot-toggle" @change="reload">
            包含爬虫
          </el-checkbox>
        </template>
      </div>

      <div v-if="tab === 'guest'" class="notice">
        只统计入口页与公开只读接口的访问：站内页面切换不单独记录，同一网络与设备的访客会合并；IP 记录完整地址。
      </div>

      <div v-if="loading" class="empty">加载中…</div>
      <div v-else-if="!items.length" class="empty">该时间范围内没有记录。</div>
      <template v-else>
        <el-table :data="items" stripe class="table">
          <template v-if="tab === 'audit'">
            <el-table-column label="时间" min-width="150">
              <template #default="{ row }">{{ row.created_at }}</template>
            </el-table-column>
            <el-table-column label="动作" min-width="150">
              <template #default="{ row }">
                <div class="name">{{ actionLabel(row.action) }}</div>
                <div class="sub">{{ row.action }}</div>
              </template>
            </el-table-column>
            <el-table-column label="操作人" min-width="110">
              <template #default="{ row }">
                {{ row.actor_name || (row.actor_id ? '用户 #' + row.actor_id : '系统') }}
                <div class="sub">{{ row.actor_role || '—' }}</div>
              </template>
            </el-table-column>
            <el-table-column label="对象" min-width="130">
              <template #default="{ row }">
                <div>{{ targetLabel(row) }}</div>
                <div v-if="row.target_user_id" class="sub">学生 #{{ row.target_user_id }}</div>
              </template>
            </el-table-column>
            <el-table-column label="IP" min-width="140" prop="ip" />
            <el-table-column label="详情" min-width="120">
              <template #default="{ row }">
                <el-popover trigger="click" width="320" placement="left">
                  <template #reference>
                    <button class="mini">查看</button>
                  </template>
                  <pre class="detail-json">{{ prettyDetail(row.detail) }}</pre>
                  <div class="sub">request_id: {{ row.request_id || '—' }}</div>
                </el-popover>
              </template>
            </el-table-column>
          </template>
          <template v-else-if="tab === 'login'">
            <el-table-column label="时间" min-width="150">
              <template #default="{ row }">{{ row.created_at }}</template>
            </el-table-column>
            <el-table-column label="用户名" min-width="120">
              <template #default="{ row }">
                <div class="name">{{ row.username_attempt || '—' }}</div>
                <div v-if="row.user_id" class="sub">用户 #{{ row.user_id }}</div>
              </template>
            </el-table-column>
            <el-table-column label="结果" width="90">
              <template #default="{ row }">
                <span class="status" :class="row.success ? 'success' : 'failed'">
                  {{ row.success ? '成功' : '失败' }}
                </span>
              </template>
            </el-table-column>
            <el-table-column label="失败原因" min-width="120">
              <template #default="{ row }">{{ row.failure_reason || '—' }}</template>
            </el-table-column>
            <el-table-column label="IP" min-width="140" prop="ip" />
            <el-table-column label="设备" width="90" prop="device_type" />
            <el-table-column label="UA / 请求" min-width="170">
              <template #default="{ row }">
                <div class="sub ua">{{ row.user_agent || '—' }}</div>
                <div class="sub">{{ row.request_id || '—' }}</div>
              </template>
            </el-table-column>
          </template>
          <template v-else>
            <el-table-column label="日期" width="110" prop="stat_date" />
            <el-table-column label="路由" min-width="170">
              <template #default="{ row }">
                <div class="name">{{ routeLabel(row.route_key) }}</div>
                <div class="sub path">{{ row.path || '—' }}</div>
              </template>
            </el-table-column>
            <el-table-column label="状态" width="90">
              <template #default="{ row }">
                <span class="status" :class="row.status_code >= 400 ? 'failed' : 'success'">
                  {{ row.status_code }}
                </span>
              </template>
            </el-table-column>
            <el-table-column label="次数" width="80" prop="hit_count" />
            <el-table-column label="平均耗时" width="100">
              <template #default="{ row }">{{ row.avg_duration_ms }} ms</template>
            </el-table-column>
            <el-table-column label="访客" width="110">
              <template #default="{ row }">
                <span class="visitor">{{ (row.visitor_key || '').slice(0, 8) || '—' }}</span>
                <span v-if="row.is_bot" class="bot-tag">爬虫</span>
              </template>
            </el-table-column>
            <el-table-column label="IP" min-width="140" prop="ip" />
            <el-table-column label="设备" width="90" prop="device_type" />
            <el-table-column label="最近访问" min-width="150">
              <template #default="{ row }">
                <div>{{ row.last_at }}</div>
                <div class="sub">首次 {{ row.first_at }}</div>
              </template>
            </el-table-column>
          </template>
        </el-table>

        <div class="load-more">
          <button class="btn ghost" :disabled="loading || !nextCursor" @click="loadMore">
            {{ nextCursor ? '加载更多' : '没有更多了' }}
          </button>
        </div>
      </template>
    </section>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import {
  exportAuditLogs,
  getAccessLogRoutes,
  getAccessLogs,
  getAuditActions,
  getAuditLogs,
  getLoginLogs,
  getTeacherAuditLogs,
  getTeacherStudents
} from '../api'
import { authState } from '../composables/auth'

const pad = (value) => String(value).padStart(2, '0')
const fmtDate = (date) => `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
const daysAgo = (days) => {
  const date = new Date()
  date.setDate(date.getDate() - days)
  return fmtDate(date)
}

const isAdmin = computed(() => authState.user?.role === 'admin')
const tab = ref('audit')
const filters = reactive({
  range: [daysAgo(6), fmtDate(new Date())],
  action: '',
  student_id: null,
  username: '',
  success: '',
  route: '',
  status: null,
  device: '',
  include_bots: false
})
const items = ref([])
const nextCursor = ref('')
const loading = ref(false)
const exporting = ref(false)
const actions = ref([])
const students = ref([])
const routes = ref([])

const statusOptions = [200, 304, 400, 403, 404, 429, 500]
const deviceOptions = [
  { value: 'desktop', label: '桌面' },
  { value: 'mobile', label: '手机' },
  { value: 'tablet', label: '平板' },
  { value: 'unknown', label: '未知' }
]

const labels = {
  'user.create': '创建账号',
  'user.bulk_create': '批量创建账号',
  'user.reset_password': '重置密码',
  'user.status': '账号状态变更',
  'user.password_change': '修改密码',
  'assignment.create': '布置作业',
  'lesson.create': '创建课程',
  'lesson.reschedule': '调课',
  'lesson.status': '课程状态变更',
  'lesson.makeup': '安排补课',
  'session.delete': '删除练习记录',
  'word.delete': '删除单词',
  'word.batch_delete': '批量删除单词',
  'audit.export': '导出审计日志',
  'settings.local_llm.update': '修改本地模型配置',
  'settings.local_llm.reset': '恢复默认模型配置'
}
const actionLabel = (action) => labels[action] || action || '—'
const routeLabel = (key) => {
  if (!key) return '—'
  return key.replace(/^api:/, '').replace(/^page:/, '页面 ')
}
const targetLabel = (row) => {
  const types = {
    user: '账号',
    student: '学生',
    assignment: '作业',
    lesson: '课程',
    session: '练习记录',
    word: '单词',
    audit_log: '审计日志'
  }
  const type = types[row.target_type] || row.target_type || '—'
  return row.target_id ? `${type} #${row.target_id}` : type
}
const prettyDetail = (detail) => JSON.stringify(detail || {}, null, 2)

const params = () => {
  const [from, to] = filters.range || []
  const result = { from, to, limit: 50 }
  if (tab.value === 'login') {
    if (filters.username) result.username = filters.username
    if (filters.success !== '') result.success = filters.success === 'true'
  } else if (tab.value === 'guest') {
    if (filters.route) result.route = filters.route
    if (filters.status) result.status = filters.status
    if (filters.device) result.device = filters.device
    if (filters.include_bots) result.include_bots = true
  } else {
    if (filters.action) result.action = filters.action
    if (filters.student_id) {
      if (isAdmin.value) result.target_user_id = filters.student_id
      else result.student_id = filters.student_id
    }
  }
  return result
}

const fetchPage = (cursor) => {
  const query = params()
  if (cursor) query.cursor = cursor
  if (tab.value === 'login') return getLoginLogs(query)
  if (tab.value === 'guest') return getAccessLogs(query)
  if (isAdmin.value) return getAuditLogs(query)
  return getTeacherAuditLogs(query)
}

const load = async (reset = true) => {
  loading.value = true
  if (reset) {
    items.value = []
    nextCursor.value = ''
  }
  try {
    const { data } = await fetchPage(reset ? '' : nextCursor.value)
    items.value = reset ? data.items || [] : [...items.value, ...(data.items || [])]
    nextCursor.value = data.next_cursor || ''
  } catch (error) {
    ElMessage.error(error?.response?.data?.detail || '加载日志失败')
  } finally {
    loading.value = false
  }
}

const reload = () => load(true)
const loadMore = () => load(false)
const switchTab = (value) => {
  tab.value = value
  reload()
}

const exportCsv = async () => {
  exporting.value = true
  try {
    const { data } = await exportAuditLogs(params())
    const url = URL.createObjectURL(new Blob([data], { type: 'text/csv;charset=utf-8' }))
    const link = document.createElement('a')
    link.href = url
    link.download = `audit-logs-${fmtDate(new Date())}.csv`
    link.click()
    URL.revokeObjectURL(url)
    ElMessage.success('已导出当前筛选结果')
  } catch (error) {
    ElMessage.error(error?.response?.data?.detail || '导出失败')
  } finally {
    exporting.value = false
  }
}

const loadMeta = async () => {
  try {
    if (isAdmin.value) {
      const [actionRes, routeRes] = await Promise.all([
        getAuditActions(),
        getAccessLogRoutes()
      ])
      actions.value = actionRes.data.items || []
      routes.value = routeRes.data.items || []
    }
    const { data } = await getTeacherStudents()
    students.value = data.items || []
  } catch {
    /* 元数据加载失败不影响日志查询 */
  }
}

onMounted(() => {
  loadMeta()
  load(true)
})
</script>

<style scoped>
.page {
  max-width: 1180px;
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
}

.panel {
  padding: 16px;
  background: var(--card);
  border: 1px solid var(--soft);
  border-radius: 14px;
  box-shadow: var(--shadow-soft);
}

.tabs {
  display: flex;
  gap: 6px;
  margin-bottom: 14px;
}

.filters {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  margin-bottom: 14px;
}

.range-picker {
  flex: 0 0 auto;
  --el-date-editor-width: 260px;
}

.bot-toggle {
  font-size: 12.5px;
  color: var(--zh);
}

.notice {
  margin: -2px 0 14px;
  padding: 9px 12px;
  border-radius: 10px;
  background: var(--hover);
  color: var(--muted);
  font-size: 12px;
  line-height: 1.6;
}

.empty {
  padding: 36px 12px;
  text-align: center;
  color: var(--muted);
  font-size: 13px;
}

.name {
  font-size: 13px;
  font-weight: 700;
  color: var(--ink);
}

.sub {
  margin-top: 2px;
  color: var(--muted);
  font-size: 11.5px;
}

.path {
  max-width: 260px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.ua {
  max-width: 240px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.visitor {
  font-family: 'Consolas', 'SFMono-Regular', monospace;
  font-size: 12px;
  color: var(--zh);
}

.bot-tag {
  margin-left: 6px;
  padding: 1px 6px;
  border-radius: 999px;
  background: var(--hover);
  color: var(--muted);
  font-size: 10px;
  font-weight: 700;
}

.status {
  padding: 2px 9px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 700;
}

.status.success {
  background: rgba(46, 160, 67, 0.12);
  color: #2ea043;
}

.status.failed {
  background: var(--accent-soft);
  color: var(--accent);
}

.btn {
  border: none;
  border-radius: 999px;
  padding: 9px 18px;
  font-size: 12.5px;
  font-weight: 700;
  font-family: inherit;
  cursor: pointer;
}

.btn.ghost {
  background: var(--card);
  color: var(--zh);
  border: 1px solid var(--soft);
}

.btn:disabled {
  opacity: 0.55;
  cursor: default;
}

.mini {
  margin-right: 6px;
  padding: 4px 12px;
  border: 1px solid var(--soft);
  border-radius: 999px;
  background: var(--card);
  color: var(--zh);
  font-size: 11.5px;
  font-weight: 600;
  font-family: inherit;
  cursor: pointer;
}

.mini.active {
  border-color: transparent;
  background: var(--accent);
  color: #fff;
}

.detail-json {
  margin: 0 0 6px;
  padding: 10px;
  border-radius: 10px;
  background: var(--hover);
  color: var(--zh);
  font-size: 11.5px;
  white-space: pre-wrap;
  word-break: break-all;
}

.load-more {
  display: flex;
  justify-content: center;
  margin-top: 16px;
}

@media (max-width: 720px) {
  .head {
    flex-direction: column;
    align-items: flex-start;
  }

  .filters {
    flex-direction: column;
    align-items: stretch;
  }

  .filter-select,
  .range-picker {
    width: 100%;
  }
}
</style>
