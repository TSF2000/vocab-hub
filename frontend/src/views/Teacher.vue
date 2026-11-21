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
        <button class="btn ghost" @click="openBatchAssign">批量布置作业</button>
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
        <el-table-column label="用户名" min-width="120" prop="username" />
        <el-table-column label="姓名" min-width="100">
          <template #default="{ row }">{{ row.display_name || '—' }}</template>
        </el-table-column>
        <el-table-column label="阶段/年级" min-width="110">
          <template #default="{ row }">{{ row.stage_grade || '—' }}</template>
        </el-table-column>
        <el-table-column label="状态" width="120">
          <template #default="{ row }">
            <el-switch
              v-model="row.status"
              active-value="active"
              inactive-value="suspended"
              inline-prompt
              active-text="启用"
              inactive-text="禁用"
              :loading="!!statusSaving[row.id]"
              :before-change="() => beforeStatusChange(row)"
            />
          </template>
        </el-table-column>
        <el-table-column label="近 7 天" min-width="130">
          <template #default="{ row }">
            <div>{{ row.week_answered }} 题 · {{ Math.round((row.week_accuracy || 0) * 100) }}%</div>
            <div class="sub">{{ row.last_active || '暂无练习' }}</div>
          </template>
        </el-table-column>
        <el-table-column label="待复习" width="80" prop="due" />
        <el-table-column label="操作" width="300" fixed="right">
          <template #default="{ row }">
            <button class="mini" @click="openDetail(row)">详情</button>
            <button class="mini primary" @click="openAssign(row)">布置作业</button>
            <button class="mini" @click="openEdit(row)">编辑</button>
            <button class="mini" @click="resetPassword(row)">重置密码</button>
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
        <el-table-column label="作业" min-width="170">
          <template #default="{ row }">
            <div class="name">{{ row.title }}</div>
            <div class="sub">{{ studentLabel(row) }}</div>
          </template>
        </el-table-column>
        <el-table-column label="形式" width="90">
          <template #default="{ row }">{{ modeLabel(row.mode) }}</template>
        </el-table-column>
        <el-table-column label="状态" width="100">
          <template #default="{ row }">
            <span class="status" :class="row.status">{{ assignmentStatusLabel(row.status) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="完成度" min-width="150">
          <template #default="{ row }">
            <el-progress
              :percentage="percent(row)"
              :stroke-width="8"
              :format="() => `${row.completed_count}/${row.target_count}`"
            />
          </template>
        </el-table-column>
        <el-table-column label="时间" min-width="190">
          <template #default="{ row }">
            <div class="sub">开始 {{ row.start_at || '立即开始' }}</div>
            <div class="sub">截止 {{ row.due_at || '不限' }}</div>
            <div v-if="row.cancelled_at" class="sub">取消 {{ row.cancelled_at }}</div>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="140" fixed="right">
          <template #default="{ row }">
            <template v-if="row.status === 'assigned' || row.status === 'in_progress'">
              <button class="mini" @click="openEditAssignment(row)">编辑</button>
              <button class="mini" @click="cancelAssignmentRow(row)">取消</button>
            </template>
            <span v-else class="sub">—</span>
          </template>
        </el-table-column>
      </el-table>
    </section>

    <el-dialog v-model="detailDialog" :title="`学生详情 · ${detailStudent?.display_name || detailStudent?.username || ''}`" width="640px">
      <div v-if="detailLoading" class="empty">加载中…</div>
      <template v-else>
        <div v-if="detailStudent" class="detail-profile">
          <span>用户名：{{ detailStudent.username }}</span>
          <span>阶段/年级：{{ detailStudent.stage_grade || '—' }}</span>
          <span>QQ：{{ detailStudent.qq || '—' }}</span>
          <span>微信：{{ detailStudent.wechat || '—' }}</span>
          <span>邮箱：{{ detailStudent.email || '—' }}</span>
          <span>电话：{{ detailStudent.phone || '—' }}</span>
        </div>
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

    <el-dialog v-model="studentDialog" :title="studentEditing ? '编辑学生' : '新建学生'" width="480px">
      <el-form label-position="top" @submit.prevent>
        <el-form-item label="用户名（登录名）">
          <el-input v-model="studentForm.username" :disabled="studentEditing" placeholder="2-32 个字符" />
        </el-form-item>
        <el-form-item label="姓名">
          <el-input v-model="studentForm.display_name" placeholder="可选" />
        </el-form-item>
        <el-form-item label="阶段 / 年级">
          <el-input v-model="studentForm.stage_grade" placeholder="如：初二" />
        </el-form-item>
        <div class="contact-grid">
          <el-form-item label="QQ">
            <el-input v-model="studentForm.qq" placeholder="可选" />
          </el-form-item>
          <el-form-item label="微信">
            <el-input v-model="studentForm.wechat" placeholder="可选" />
          </el-form-item>
          <el-form-item label="邮箱">
            <el-input v-model="studentForm.email" placeholder="可选" />
          </el-form-item>
          <el-form-item label="电话">
            <el-input v-model="studentForm.phone" placeholder="可选" />
          </el-form-item>
        </div>
      </el-form>
      <div v-if="!studentEditing" class="hint">初始密码为 123456，学生首次登录后必须修改。</div>
      <div v-else class="hint">用户名不可修改；联系方式均可留空。</div>
      <template #footer>
        <el-button @click="studentDialog = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="submitStudent">
          {{ studentEditing ? '保存' : '创建' }}
        </el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="bulkDialog" title="CSV 批量建号" width="560px">
      <div class="hint">
        第一行为表头，字段：username,display_name,stage_grade,qq,wechat,email,phone。
        旧表头 stage,grade 仍兼容；初始密码统一为 123456。
      </div>
      <el-input
        v-model="bulkText"
        type="textarea"
        :rows="10"
        placeholder="username,display_name,stage_grade,qq,phone&#10;stu001,张三,初二,12345678,13800000000&#10;stu002,李四,初二,,"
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

    <el-dialog v-model="assignDialog" :title="assignBatch ? '批量布置作业' : '布置作业'" width="520px">
      <el-form label-position="top" @submit.prevent>
        <el-form-item label="学生">
          <el-input v-if="!assignBatch" :model-value="assignStudentName" disabled />
          <el-select
            v-else
            v-model="assignForm.student_ids"
            multiple
            filterable
            collapse-tags
            collapse-tags-tooltip
            placeholder="选择学生（可多选）"
            class="full"
          >
            <el-option
              v-for="student in students"
              :key="student.id"
              :label="studentOptionLabel(student)"
              :value="student.id"
              :disabled="student.status !== 'active'"
            />
          </el-select>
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
        <el-form-item label="作业形式">
          <el-radio-group v-model="assignForm.mode">
            <el-radio-button v-for="item in PRACTICE_MODES" :key="item.key" :label="item.key">
              {{ item.name }}
            </el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="开始时间">
          <el-date-picker
            v-model="assignForm.start_at"
            type="datetime"
            value-format="YYYY-MM-DD HH:mm:ss"
            placeholder="可选，留空立即开始"
            class="full"
          />
        </el-form-item>
        <el-form-item label="截止时间">
          <el-date-picker
            v-model="assignForm.due_at"
            type="datetime"
            value-format="YYYY-MM-DD HH:mm:ss"
            placeholder="可选"
            class="full"
          />
        </el-form-item>
        <el-form-item label="作业标题">
          <el-input v-model="assignForm.title" placeholder="留空则使用词表名称" />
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

    <el-dialog v-model="assignmentEditDialog" title="编辑作业" width="460px">
      <el-form label-position="top" @submit.prevent>
        <el-form-item label="作业形式">
          <el-input :model-value="modeLabel(assignmentEditForm.mode)" disabled />
        </el-form-item>
        <el-form-item label="开始时间">
          <el-date-picker
            v-model="assignmentEditForm.start_at"
            type="datetime"
            value-format="YYYY-MM-DD HH:mm:ss"
            placeholder="留空立即开始"
            class="full"
          />
        </el-form-item>
        <el-form-item label="截止时间">
          <el-date-picker
            v-model="assignmentEditForm.due_at"
            type="datetime"
            value-format="YYYY-MM-DD HH:mm:ss"
            placeholder="可选"
            class="full"
          />
        </el-form-item>
        <el-form-item label="作业标题">
          <el-input v-model="assignmentEditForm.title" />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="assignmentEditForm.note" type="textarea" :rows="2" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="assignmentEditDialog = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="submitAssignmentEdit">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="batchResultDialog" title="布置结果" width="480px">
      <div class="hint">
        共 {{ batchResult?.summary?.total || 0 }} 人，成功 {{ batchResult?.summary?.created || 0 }} 人，
        失败 {{ batchResult?.summary?.failed || 0 }} 人。
      </div>
      <ul v-if="batchResult?.failed?.length" class="batch-fail-list">
        <li v-for="item in batchResult.failed" :key="item.student_id">
          {{ item.student_name || `学生 #${item.student_id}` }}：{{ item.reason }}
        </li>
      </ul>
      <template #footer>
        <el-button type="primary" @click="batchResultDialog = false">知道了</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import StaffTabs from '../components/StaffTabs.vue'
import { PRACTICE_MODES, modeLabel } from '../constants/practice'
import {
  getTeacherStudents,
  createTeacherStudent,
  updateTeacherStudent,
  bulkCreateStudents,
  resetStudentPassword,
  updateStudentStatus,
  getWordLists,
  createAssignment,
  createAssignmentsBatch,
  updateAssignment,
  cancelAssignment,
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
const statusSaving = ref({})

const detailDialog = ref(false)
const detailLoading = ref(false)
const detailStudent = ref(null)
const detailOverview = ref(null)
const detailPlan = ref(null)
const detailPlanItems = ref([])

const studentDialog = ref(false)
const studentEditing = ref(false)
const editingStudentId = ref(null)
const studentForm = ref(emptyStudent())

const bulkDialog = ref(false)
const bulkText = ref('')
const bulkResult = ref(null)

const assignDialog = ref(false)
const assignBatch = ref(false)
const assignStudentName = ref('')
const assignForm = ref(emptyAssign())

const assignmentEditDialog = ref(false)
const assignmentEditForm = ref(emptyAssignmentEdit())

const batchResultDialog = ref(false)
const batchResult = ref(null)

const assignableCount = computed(
  () => students.value.filter((student) => student.status === 'active').length
)

function emptyStudent() {
  return {
    username: '',
    display_name: '',
    stage_grade: '',
    qq: '',
    wechat: '',
    email: '',
    phone: ''
  }
}

function emptyAssign() {
  return {
    student_ids: [],
    word_list_id: null,
    mode: 'mix',
    title: '',
    start_at: '',
    due_at: '',
    note: ''
  }
}

function emptyAssignmentEdit() {
  return { id: null, title: '', mode: 'mix', start_at: '', due_at: '', note: '' }
}

const assignmentStatusLabel = (status) => ({
  assigned: '待开始',
  in_progress: '进行中',
  completed: '已完成',
  cancelled: '已取消'
}[status] || status)

const studentLabel = (row) => row.student_name || `学生 #${row.student_id}`

const studentOptionLabel = (student) => {
  const name = student.display_name ? `${student.display_name}（${student.username}）` : student.username
  return student.status === 'active' ? name : `${name} · 已禁用`
}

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
  studentEditing.value = false
  editingStudentId.value = null
  studentForm.value = emptyStudent()
  studentDialog.value = true
}

const openEdit = (row) => {
  studentEditing.value = true
  editingStudentId.value = row.id
  studentForm.value = {
    username: row.username,
    display_name: row.display_name || '',
    stage_grade: row.stage_grade || '',
    qq: row.qq || '',
    wechat: row.wechat || '',
    email: row.email || '',
    phone: row.phone || ''
  }
  studentDialog.value = true
}

const validateContacts = () => {
  const form = studentForm.value
  if (form.qq.trim() && !/^\d{5,12}$/.test(form.qq.trim())) {
    ElMessage.warning('QQ 号需为 5-12 位数字')
    return false
  }
  if (form.email.trim() && !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(form.email.trim())) {
    ElMessage.warning('邮箱格式不正确')
    return false
  }
  if (form.phone.trim() && !/^[0-9+\-\s]{6,20}$/.test(form.phone.trim())) {
    ElMessage.warning('电话格式不正确')
    return false
  }
  return true
}

const submitStudent = async () => {
  const form = studentForm.value
  if (!studentEditing.value && !form.username.trim()) {
    ElMessage.warning('请输入用户名')
    return
  }
  if (!validateContacts()) return
  saving.value = true
  try {
    const payload = {
      display_name: form.display_name.trim(),
      stage_grade: form.stage_grade.trim(),
      qq: form.qq.trim(),
      wechat: form.wechat.trim(),
      email: form.email.trim(),
      phone: form.phone.trim()
    }
    if (studentEditing.value) {
      await updateTeacherStudent(editingStudentId.value, payload)
      ElMessage.success('学生信息已更新')
    } else {
      await createTeacherStudent({ ...payload, username: form.username.trim() })
      ElMessage.success('学生已创建，初始密码 123456')
    }
    studentDialog.value = false
    await loadStudents()
  } catch (error) {
    ElMessage.error(error?.response?.data?.detail || '保存失败')
  } finally {
    saving.value = false
  }
}

const beforeStatusChange = async (row) => {
  const next = row.status === 'active' ? 'suspended' : 'active'
  statusSaving.value[row.id] = true
  try {
    await updateStudentStatus(row.id, next)
    ElMessage.success(next === 'active' ? '已启用' : '已禁用，该学生已退出登录')
    return true
  } catch (error) {
    ElMessage.error(error?.response?.data?.detail || '状态更新失败')
    return false
  } finally {
    statusSaving.value[row.id] = false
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

const ensureWordLists = async () => {
  if (wordLists.value.length) return
  try {
    const { data } = await getWordLists()
    wordLists.value = data || []
  } catch (error) {
    ElMessage.error(error?.response?.data?.detail || '加载词表失败')
  }
}

const openAssign = async (row) => {
  assignBatch.value = false
  assignStudentName.value = row.display_name || row.username
  assignForm.value = emptyAssign()
  assignForm.value.student_ids = [row.id]
  assignDialog.value = true
  await ensureWordLists()
}

const openBatchAssign = async () => {
  if (!assignableCount.value) {
    ElMessage.warning('还没有可布置作业的启用学生')
    return
  }
  assignBatch.value = true
  assignStudentName.value = ''
  assignForm.value = emptyAssign()
  assignDialog.value = true
  await ensureWordLists()
}

const validateWindow = (start, due) => {
  if (start && due && due < start) {
    ElMessage.warning('截止时间不能早于开始时间')
    return false
  }
  return true
}

const submitAssign = async () => {
  const form = assignForm.value
  if (!form.student_ids.length) {
    ElMessage.warning('请选择学生')
    return
  }
  if (!form.word_list_id) {
    ElMessage.warning('请选择词表')
    return
  }
  if (!validateWindow(form.start_at, form.due_at)) return
  const payload = {
    word_list_id: form.word_list_id,
    title: form.title,
    mode: form.mode,
    start_at: form.start_at || '',
    due_at: form.due_at || '',
    note: form.note
  }
  saving.value = true
  try {
    if (assignBatch.value) {
      const { data } = await createAssignmentsBatch({
        ...payload,
        student_ids: form.student_ids
      })
      assignDialog.value = false
      await Promise.all([loadAssignments(), loadStudents()])
      if (data.failed?.length) {
        batchResult.value = data
        batchResultDialog.value = true
      } else {
        ElMessage.success(`已布置给 ${data.summary.created} 名学生`)
      }
    } else {
      await createAssignment({ ...payload, student_id: form.student_ids[0] })
      assignDialog.value = false
      ElMessage.success('作业已布置')
      await Promise.all([loadAssignments(), loadStudents()])
    }
  } catch (error) {
    ElMessage.error(error?.response?.data?.detail || '布置失败')
  } finally {
    saving.value = false
  }
}

const openEditAssignment = (row) => {
  assignmentEditForm.value = {
    id: row.id,
    title: row.title || '',
    mode: row.mode || 'mix',
    start_at: row.start_at || '',
    due_at: row.due_at || '',
    note: row.note || ''
  }
  assignmentEditDialog.value = true
}

const submitAssignmentEdit = async () => {
  const form = assignmentEditForm.value
  if (!validateWindow(form.start_at, form.due_at)) return
  saving.value = true
  try {
    await updateAssignment(form.id, {
      title: form.title,
      start_at: form.start_at || '',
      due_at: form.due_at || '',
      note: form.note
    })
    assignmentEditDialog.value = false
    ElMessage.success('作业已更新')
    await Promise.all([loadAssignments(), loadStudents()])
  } catch (error) {
    ElMessage.error(error?.response?.data?.detail || '保存失败')
  } finally {
    saving.value = false
  }
}

const cancelAssignmentRow = async (row) => {
  try {
    await ElMessageBox.confirm(
      `确定取消「${row.title}」吗？已产生的练习记录会保留，学生将无法继续。`,
      '取消作业',
      { confirmButtonText: '取消作业', cancelButtonText: '返回', type: 'warning' }
    )
  } catch {
    return
  }
  try {
    await cancelAssignment(row.id)
    ElMessage.success('作业已取消')
    await Promise.all([loadAssignments(), loadStudents()])
  } catch (error) {
    ElMessage.error(error?.response?.data?.detail || '取消失败')
  }
}

onMounted(() => {
  loadStudents()
  loadAssignments()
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

.head-actions {
  display: flex;
  flex-wrap: wrap;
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

.detail-profile {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 16px;
  margin-bottom: 12px;
  color: var(--muted);
  font-size: 12px;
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

.status.cancelled {
  background: rgba(221, 93, 93, 0.12);
  color: #bf4a4a;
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

.contact-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 0 12px;
}

.bulk-result {
  margin-top: 12px;
  font-size: 12.5px;
  color: var(--zh);
}

.batch-fail-list {
  margin: 10px 0 0;
  padding-left: 18px;
  color: var(--accent);
  font-size: 12.5px;
  line-height: 1.8;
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

  .contact-grid {
    grid-template-columns: 1fr;
  }
}
</style>
