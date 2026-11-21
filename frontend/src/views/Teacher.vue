<template>
  <div class="page">
    <StaffTabs />
    <header class="head">
      <div>
        <div class="kicker">TEACHING · STUDENTS</div>
        <h1>教学管理</h1>
        <div class="muted">管理学生账号、重置密码、布置词表作业</div>
      </div>
      <div class="head-actions">
        <button class="btn ghost" @click="openBulk">CSV 批量建号</button>
        <button class="btn primary" @click="openCreate">+ 新建学生</button>
      </div>
    </header>

    <section class="panel">
      <div class="panel-head">
        <h2>学生</h2>
        <button class="mini" @click="loadStudents">刷新</button>
      </div>
      <div v-if="loading" class="empty">加载中…</div>
      <div v-else-if="!students.length" class="empty">还没有学生，先新建或批量导入。</div>
      <el-table v-else :data="students" stripe class="table">
        <el-table-column label="学生" min-width="140">
          <template #default="{ row }">
            <div class="name">{{ row.display_name || row.username }}</div>
            <div class="sub">@{{ row.username }}</div>
          </template>
        </el-table-column>
        <el-table-column label="年级/阶段" min-width="110">
          <template #default="{ row }">
            {{ [row.stage, row.grade].filter(Boolean).join(' · ') || '—' }}
          </template>
        </el-table-column>
        <el-table-column label="状态" width="90">
          <template #default="{ row }">
            <span class="status" :class="row.status">{{ statusLabel(row.status) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="近 7 天" min-width="130">
          <template #default="{ row }">
            <div>{{ row.week_answered }} 题 · {{ Math.round((row.week_accuracy || 0) * 100) }}%</div>
            <div class="sub">{{ row.last_active || '暂无练习' }}</div>
          </template>
        </el-table-column>
        <el-table-column label="待复习" width="80" prop="due" />
        <el-table-column label="操作" width="330" fixed="right">
          <template #default="{ row }">
            <button class="mini" @click="openDetail(row)">详情</button>
            <button class="mini primary" @click="openAssign(row)">布置作业</button>
            <button class="mini" @click="resetPassword(row)">重置密码</button>
            <el-dropdown trigger="click" @command="(status) => changeStatus(row, status)">
              <button class="mini">状态</button>
              <template #dropdown>
                <el-dropdown-menu>
                  <el-dropdown-item command="active">在读</el-dropdown-item>
                  <el-dropdown-item command="suspended">停用</el-dropdown-item>
                  <el-dropdown-item command="graduated">结课</el-dropdown-item>
                </el-dropdown-menu>
              </template>
            </el-dropdown>
          </template>
        </el-table-column>
      </el-table>
    </section>

    <section class="panel">
      <div class="panel-head">
        <h2>已布置作业</h2>
        <button class="mini" @click="loadAssignments">刷新</button>
      </div>
      <div v-if="assignmentLoading" class="empty">加载中…</div>
      <div v-else-if="!assignments.length" class="empty">还没有布置作业。</div>
      <el-table v-else :data="assignments" stripe class="table">
        <el-table-column label="作业" min-width="160">
          <template #default="{ row }">
            <div class="name">{{ row.title }}</div>
            <div class="sub">学生 #{{ row.student_id }}</div>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="100">
          <template #default="{ row }">
            <span class="status" :class="row.status">{{ assignmentStatusLabel(row.status) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="完成度" min-width="160">
          <template #default="{ row }">
            <el-progress
              :percentage="percent(row)"
              :stroke-width="8"
              :format="() => `${row.completed_count}/${row.target_count}`"
            />
          </template>
        </el-table-column>
        <el-table-column label="截止时间" min-width="150">
          <template #default="{ row }">{{ row.due_at || '不限' }}</template>
        </el-table-column>
        <el-table-column label="布置时间" min-width="150" prop="assigned_at" />
      </el-table>
    </section>

    <el-dialog v-model="detailDialog" :title="`学生详情 · ${detailStudent?.display_name || detailStudent?.username || ''}`" width="640px">
      <div v-if="detailLoading" class="empty">加载中…</div>
      <template v-else>
        <div v-if="detailOverview" class="detail-stats">
          <div><b>{{ detailOverview.today_answered }}</b><span>今日已答</span></div>
          <div><b>{{ Math.round((detailOverview.today_accuracy || 0) * 100) }}%</b><span>今日正确率</span></div>
          <div><b>{{ detailOverview.due }}</b><span>待复习</span></div>
          <div><b>{{ detailOverview.open_assignments }}</b><span>未完成作业</span></div>
        </div>
        <div v-if="detailPlan" class="detail-plan">
          <div class="detail-plan-head">
            <div>
              <div class="name">今日复习计划</div>
              <div class="sub">
                {{ detailPlanItems.length ? `${detailPlanItems.length} 个词` : '今天没有需要复习的词' }}
                <span v-if="detailPlan"> · {{ detailPlan.plan_date }}</span>
              </div>
            </div>
            <span v-if="detailPlan && detailPlanItems.length" class="status" :class="detailPlan.mode === 'model' ? 'completed' : 'suspended'">
              {{ detailPlan.mode === 'model' ? '模型推荐' : '规则复习' }}
            </span>
          </div>
          <div v-if="detailPlan && detailPlan.degraded" class="detail-warn">
            模型不可用或返回不合格，已按规则选词（{{ detailPlan.degrade_reason || 'unknown' }}）
          </div>
          <ul v-if="detailPlanItems.length" class="detail-words">
            <li v-for="item in detailPlanItems" :key="item.word_id">
              <b>{{ item.word }}</b>
              <span>{{ item.reason }}</span>
            </li>
          </ul>
          <div v-else class="empty detail-empty">学生今天还没有生成复习计划，或没有可复习的错词。</div>
        </div>
      </template>
    </el-dialog>

    <el-dialog v-model="createDialog" title="新建学生" width="440px">
      <el-form label-position="top" @submit.prevent>
        <el-form-item label="用户名（登录名）">
          <el-input v-model="createForm.username" placeholder="2-32 个字符" />
        </el-form-item>
        <el-form-item label="显示姓名">
          <el-input v-model="createForm.display_name" placeholder="可选" />
        </el-form-item>
        <el-form-item label="阶段 / 年级">
          <el-input v-model="createForm.stage" placeholder="如：初中" />
          <el-input v-model="createForm.grade" placeholder="如：初二" style="margin-top: 8px" />
        </el-form-item>
        <el-form-item label="目标考试 / 日期">
          <el-input v-model="createForm.target_exam" placeholder="如：中考" />
          <el-input v-model="createForm.target_date" placeholder="如：2027-06" style="margin-top: 8px" />
        </el-form-item>
        <el-form-item label="教材">
          <el-input v-model="createForm.textbook" placeholder="可选" />
        </el-form-item>
      </el-form>
      <div class="hint">初始密码为 123456，学生首次登录后必须修改。</div>
      <template #footer>
        <el-button @click="createDialog = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="submitCreate">创建</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="bulkDialog" title="CSV 批量建号" width="560px">
      <div class="hint">
        第一行为表头，字段：username,display_name,stage,grade,target_exam,target_date,textbook。
        初始密码统一为 123456。
      </div>
      <el-input
        v-model="bulkText"
        type="textarea"
        :rows="10"
        placeholder="username,display_name,stage,grade&#10;stu001,张三,初中,初二&#10;stu002,李四,初中,初二"
      />
      <div v-if="bulkResult" class="bulk-result">
        <div>已创建 {{ bulkResult.created }} 个学生；初始密码 {{ bulkResult.initial_password }}</div>
        <div v-for="err in bulkResult.errors" :key="err.line" class="error-line">
          第 {{ err.line }} 行：{{ err.error }}
        </div>
      </div>
      <template #footer>
        <el-button @click="bulkDialog = false">关闭</el-button>
        <el-button type="primary" :loading="saving" @click="submitBulk">导入</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="assignDialog" title="布置作业" width="460px">
      <el-form label-position="top" @submit.prevent>
        <el-form-item label="学生">
          <el-input :model-value="assignForm.studentName" disabled />
        </el-form-item>
        <el-form-item label="词表">
          <el-select v-model="assignForm.word_list_id" placeholder="选择词表" class="full" filterable>
            <el-option
              v-for="list in wordLists"
              :key="list.id"
              :label="`${list.title}（${list.word_count} 词）`"
              :value="list.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="作业标题">
          <el-input v-model="assignForm.title" placeholder="留空则使用词表名称" />
        </el-form-item>
        <el-form-item label="截止时间">
          <el-date-picker
            v-model="assignForm.due_at"
            type="datetime"
            value-format="YYYY-MM-DD HH:mm:ss"
            placeholder="可选（Asia/Shanghai）"
            class="full"
          />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="assignForm.note" type="textarea" :rows="2" placeholder="可选" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="assignDialog = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="submitAssign">布置</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import StaffTabs from '../components/StaffTabs.vue'
import {
  getTeacherStudents,
  createTeacherStudent,
  bulkCreateStudents,
  resetStudentPassword,
  updateStudentStatus,
  getWordLists,
  createAssignment,
  getTeacherAssignments,
  getStudentOverview,
  getStudentDailyPlan
} from '../api'

const students = ref([])
const assignments = ref([])
const wordLists = ref([])
const loading = ref(false)
const assignmentLoading = ref(false)
const saving = ref(false)

const createDialog = ref(false)
const bulkDialog = ref(false)
const assignDialog = ref(false)
const bulkText = ref('')
const bulkResult = ref(null)
const detailDialog = ref(false)
const detailLoading = ref(false)
const detailStudent = ref(null)
const detailOverview = ref(null)
const detailPlan = ref(null)
const detailPlanItems = ref([])

const emptyCreate = () => ({
  username: '',
  display_name: '',
  stage: '',
  grade: '',
  target_exam: '',
  target_date: '',
  textbook: ''
})
const createForm = ref(emptyCreate())

const assignForm = ref({
  studentId: null,
  studentName: '',
  word_list_id: null,
  title: '',
  due_at: '',
  note: ''
})

const statusLabel = (status) => ({
  active: '在读',
  suspended: '停用',
  graduated: '结课'
}[status] || status)

const assignmentStatusLabel = (status) => ({
  assigned: '待开始',
  in_progress: '进行中',
  completed: '已完成',
  cancelled: '已取消'
}[status] || status)

const percent = (row) => {
  if (!row.target_count) return 0
  return Math.min(100, Math.round((row.completed_count / row.target_count) * 100))
}

const loadStudents = async () => {
  loading.value = true
  try {
    const { data } = await getTeacherStudents()
    students.value = data.items || []
  } catch (error) {
    ElMessage.error(error?.response?.data?.detail || '加载学生失败')
  } finally {
    loading.value = false
  }
}

const loadAssignments = async () => {
  assignmentLoading.value = true
  try {
    const { data } = await getTeacherAssignments()
    assignments.value = data.items || []
  } catch (error) {
    ElMessage.error(error?.response?.data?.detail || '加载作业失败')
  } finally {
    assignmentLoading.value = false
  }
}

const openCreate = () => {
  createForm.value = emptyCreate()
  createDialog.value = true
}

const submitCreate = async () => {
  if (!createForm.value.username.trim()) {
    ElMessage.warning('请输入用户名')
    return
  }
  saving.value = true
  try {
    await createTeacherStudent({
      ...createForm.value,
      username: createForm.value.username.trim()
    })
    createDialog.value = false
    ElMessage.success('学生已创建，初始密码 123456')
    await loadStudents()
  } catch (error) {
    ElMessage.error(error?.response?.data?.detail || '创建失败')
  } finally {
    saving.value = false
  }
}

const openBulk = () => {
  bulkText.value = ''
  bulkResult.value = null
  bulkDialog.value = true
}

const submitBulk = async () => {
  if (!bulkText.value.trim()) {
    ElMessage.warning('请粘贴 CSV 内容')
    return
  }
  saving.value = true
  try {
    const { data } = await bulkCreateStudents(bulkText.value)
    bulkResult.value = data
    ElMessage.success(`已创建 ${data.created} 个学生`)
    await loadStudents()
  } catch (error) {
    ElMessage.error(error?.response?.data?.detail || '导入失败')
  } finally {
    saving.value = false
  }
}

const resetPassword = async (row) => {
  try {
    await ElMessageBox.confirm(
      `确定把 ${row.display_name || row.username} 的密码重置为 123456 吗？该学生当前登录会立即失效。`,
      '重置密码',
      { confirmButtonText: '重置', cancelButtonText: '取消', type: 'warning' }
    )
  } catch {
    return
  }
  try {
    await resetStudentPassword(row.id)
    ElMessage.success('密码已重置为 123456，学生下次登录需修改')
    await loadStudents()
  } catch (error) {
    ElMessage.error(error?.response?.data?.detail || '重置失败')
  }
}

const changeStatus = async (row, status) => {
  if (row.status === status) return
  if (status !== 'active') {
    try {
      await ElMessageBox.confirm(
        `确定把 ${row.display_name || row.username} 设为「${statusLabel(status)}」吗？已有登录会立即失效。`,
        '修改状态',
        { confirmButtonText: '确定', cancelButtonText: '取消', type: 'warning' }
      )
    } catch {
      return
    }
  }
  try {
    await updateStudentStatus(row.id, status)
    ElMessage.success('状态已更新')
    await loadStudents()
  } catch (error) {
    ElMessage.error(error?.response?.data?.detail || '更新失败')
  }
}

const openDetail = async (row) => {
  detailDialog.value = true
  detailStudent.value = row
  detailLoading.value = true
  detailOverview.value = null
  detailPlan.value = null
  detailPlanItems.value = []
  try {
    // 计划接口在旧后端上可能尚不存在，失败时只隐藏计划区，不影响详情其他内容
    const [overview, plan] = await Promise.allSettled([
      getStudentOverview(row.id),
      getStudentDailyPlan(row.id)
    ])
    if (overview.status === 'fulfilled') {
      detailOverview.value = overview.value.data
    } else {
      ElMessage.error(overview.reason?.response?.data?.detail || '加载学生详情失败')
    }
    if (plan.status === 'fulfilled') {
      detailPlan.value = plan.value.data.plan || null
      detailPlanItems.value = plan.value.data.items || []
    }
  } finally {
    detailLoading.value = false
  }
}

const openAssign = async (row) => {
  assignForm.value = {
    studentId: row.id,
    studentName: row.display_name || row.username,
    word_list_id: null,
    title: '',
    due_at: '',
    note: ''
  }
  assignDialog.value = true
  if (!wordLists.value.length) {
    try {
      const { data } = await getWordLists()
      wordLists.value = data || []
    } catch (error) {
      ElMessage.error(error?.response?.data?.detail || '加载词表失败')
    }
  }
}

const submitAssign = async () => {
  if (!assignForm.value.word_list_id) {
    ElMessage.warning('请选择词表')
    return
  }
  saving.value = true
  try {
    await createAssignment({
      student_id: assignForm.value.studentId,
      word_list_id: assignForm.value.word_list_id,
      title: assignForm.value.title,
      due_at: assignForm.value.due_at || '',
      note: assignForm.value.note
    })
    assignDialog.value = false
    ElMessage.success('作业已布置')
    await Promise.all([loadAssignments(), loadStudents()])
  } catch (error) {
    ElMessage.error(error?.response?.data?.detail || '布置失败')
  } finally {
    saving.value = false
  }
}

onMounted(() => {
  loadStudents()
  loadAssignments()
})
</script>

<style scoped>
.page {
  max-width: 1100px;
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
  gap: 10px;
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

h2 {
  margin: 0;
  font-size: 15px;
  color: var(--ink);
}

.muted {
  color: var(--muted);
  font-size: 12.5px;
}

.panel {
  margin-bottom: 16px;
  padding: 16px;
  background: var(--card);
  border: 1px solid var(--soft);
  border-radius: 14px;
  box-shadow: var(--shadow-soft);
}

.panel-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 10px;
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

.detail-stats {
  display: flex;
  gap: 28px;
  padding: 12px 14px;
  margin-bottom: 12px;
  background: var(--hover);
  border-radius: 12px;
}

.detail-stats div {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.detail-stats b {
  font-size: 18px;
  color: var(--ink);
}

.detail-stats span {
  font-size: 11px;
  color: var(--muted);
}

.detail-plan {
  padding: 14px;
  border: 1px solid var(--soft);
  border-radius: 12px;
}

.detail-plan-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}

.detail-warn {
  margin-top: 8px;
  padding: 7px 10px;
  border-radius: 8px;
  background: rgba(255, 159, 10, 0.1);
  color: #b26a00;
  font-size: 11.5px;
}

.detail-words {
  margin: 10px 0 0;
  padding: 0;
  list-style: none;
  display: grid;
  gap: 6px;
}

.detail-words li {
  display: flex;
  gap: 10px;
  font-size: 12px;
}

.detail-words b {
  min-width: 90px;
  color: var(--ink);
}

.detail-words span {
  color: var(--muted);
}

.detail-empty {
  padding: 18px 0;
}

.status {
  padding: 2px 9px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 700;
  background: var(--hover);
  color: var(--muted);
}

.status.active {
  background: rgba(46, 160, 67, 0.12);
  color: #2ea043;
}

.status.suspended {
  background: var(--accent-soft);
  color: var(--accent);
}

.status.in_progress {
  background: rgba(79, 107, 237, 0.12);
  color: var(--accent-2);
}

.status.completed {
  background: rgba(46, 160, 67, 0.12);
  color: #2ea043;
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

.btn.primary {
  background: var(--accent);
  color: #fff;
}

.btn.ghost {
  background: var(--card);
  color: var(--zh);
  border: 1px solid var(--soft);
}

.mini {
  margin-right: 6px;
  padding: 4px 10px;
  border: 1px solid var(--soft);
  border-radius: 999px;
  background: var(--card);
  color: var(--zh);
  font-size: 11.5px;
  font-weight: 600;
  font-family: inherit;
  cursor: pointer;
}

.mini.primary {
  border-color: transparent;
  background: var(--accent-soft);
  color: var(--accent);
}

.hint {
  color: var(--muted);
  font-size: 12px;
  line-height: 1.7;
}

.full {
  width: 100%;
}

.bulk-result {
  margin-top: 12px;
  font-size: 12.5px;
  color: var(--zh);
}

.error-line {
  color: var(--accent);
  margin-top: 4px;
}

@media (max-width: 720px) {
  .head {
    flex-direction: column;
    align-items: flex-start;
  }
}
</style>
