<template>
  <div class="page">
    <StaffTabs />
    <header class="head">
      <div>
        <div class="kicker">TEACHING · SCHEDULE</div>
        <h1>排课</h1>
        <div class="muted">按周查看课程，支持调课、请假、取消与补课</div>
      </div>
      <div class="head-actions">
        <button class="btn ghost" @click="openCreate()">+ 新建课程</button>
      </div>
    </header>

    <section class="panel">
      <div class="toolbar">
        <div class="week-nav">
          <button class="mini" @click="shiftWeek(-1)">上一周</button>
          <button class="mini" @click="gotoThisWeek">本周</button>
          <button class="mini" @click="shiftWeek(1)">下一周</button>
          <span class="range">{{ rangeLabel }}</span>
        </div>
        <div class="toolbar-right">
          <el-select
            v-model="studentFilter"
            clearable
            placeholder="全部学生"
            class="filter-select"
            @change="load"
          >
            <el-option
              v-for="student in students"
              :key="student.id"
              :label="student.display_name || student.username"
              :value="student.id"
            />
          </el-select>
          <div class="view-switch">
            <button class="mini" :class="{ active: view === 'week' }" @click="view = 'week'">周视图</button>
            <button class="mini" :class="{ active: view === 'day' }" @click="view = 'day'">日视图</button>
          </div>
        </div>
      </div>

      <div v-if="loading" class="empty">加载中…</div>
      <div v-else-if="!lessons.length" class="empty">这一周还没有课程，点击「新建课程」开始排课。</div>
      <div v-else-if="view === 'week'" class="week-wrap">
      <div class="week">
        <div class="corner"></div>
        <div v-for="day in weekDays" :key="'h' + day.key" class="day-head" :class="{ today: day.key === todayKey }">
          <span class="dow">{{ day.dow }}</span>
          <span class="dnum">{{ day.label }}</span>
        </div>
        <template v-for="hour in hours" :key="hour">
          <div class="time-cell">{{ hour }}:00</div>
          <div
            v-for="day in weekDays"
            :key="day.key + '-' + hour"
            class="cell"
            @click="openCreate(day.key, hour)"
          >
            <button
              v-for="lesson in lessonsAt(day.key, hour)"
              :key="lesson.id"
              class="lesson-card"
              :class="lesson.status"
              @click.stop="openDetail(lesson)"
            >
              <span class="lesson-time">{{ timeRange(lesson) }}</span>
              <span class="lesson-name">{{ lesson.student_name || '学生 #' + lesson.student_id }}</span>
              <span class="lesson-meta">
                {{ statusLabel(lesson.status) }} · {{ typeLabel(lesson.lesson_type) }}
                <template v-if="lesson.assignment_count"> · 作业 {{ lesson.assignment_count }}</template>
              </span>
            </button>
          </div>
        </template>
      </div>
      </div>
      <div v-else class="day-list">
        <section v-for="day in weekDays" :key="day.key" class="day-section">
          <div class="day-title" :class="{ today: day.key === todayKey }">
            {{ day.dow }} · {{ day.label }}
          </div>
          <div v-if="!dayLessons(day.key).length" class="day-empty">无课程</div>
          <article
            v-for="lesson in dayLessons(day.key)"
            :key="lesson.id"
            class="record"
            @click="openDetail(lesson)"
          >
            <div class="record-time">
              <div class="time">{{ timeRange(lesson) }}</div>
              <div class="muted">{{ typeLabel(lesson.lesson_type) }}</div>
            </div>
            <div class="record-main">
              <div class="record-title">
                {{ lesson.student_name || '学生 #' + lesson.student_id }}
                <span class="status" :class="lesson.status">{{ statusLabel(lesson.status) }}</span>
              </div>
              <div class="record-meta">
                <span v-if="lesson.location">{{ locationLabel(lesson.location) }}</span>
                <span v-if="lesson.note">{{ lesson.note }}</span>
              </div>
            </div>
          </article>
        </section>
      </div>
    </section>

    <el-dialog v-model="createDialog" title="新建课程" width="440px">
      <el-form label-position="top" @submit.prevent>
        <el-form-item label="学生">
          <el-select v-model="createForm.student_id" placeholder="选择学生" class="full">
            <el-option
              v-for="student in students"
              :key="student.id"
              :label="student.display_name || student.username"
              :value="student.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="日期">
          <el-date-picker v-model="createForm.date" type="date" value-format="YYYY-MM-DD" class="full" />
        </el-form-item>
        <el-form-item label="开始时间 / 时长">
          <div class="inline">
            <el-time-select
              v-model="createForm.start"
              start="06:00"
              step="00:15"
              end="23:00"
              placeholder="开始时间"
              class="full"
            />
            <el-select v-model="createForm.duration" class="duration">
              <el-option :value="45" label="45 分钟" />
              <el-option :value="60" label="60 分钟" />
              <el-option :value="90" label="90 分钟" />
              <el-option :value="120" label="120 分钟" />
            </el-select>
          </div>
        </el-form-item>
        <el-form-item label="类型 / 地点">
          <div class="inline">
            <el-select v-model="createForm.lesson_type" class="full">
              <el-option value="regular" label="常规课" />
              <el-option value="trial" label="试听课" />
            </el-select>
            <el-select v-model="createForm.location" class="full">
              <el-option value="online" label="线上" />
              <el-option value="offline" label="线下" />
              <el-option value="" label="未填写" />
            </el-select>
          </div>
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="createForm.note" type="textarea" :rows="2" placeholder="可选" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createDialog = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="submitCreate">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="editDialog" :title="editMode === 'makeup' ? '安排补课' : '调课'" width="420px">
      <el-form label-position="top" @submit.prevent>
        <el-form-item label="日期">
          <el-date-picker v-model="editForm.date" type="date" value-format="YYYY-MM-DD" class="full" />
        </el-form-item>
        <el-form-item label="开始时间 / 时长">
          <div class="inline">
            <el-time-select
              v-model="editForm.start"
              start="06:00"
              step="00:15"
              end="23:00"
              placeholder="开始时间"
              class="full"
            />
            <el-select v-model="editForm.duration" class="duration">
              <el-option :value="45" label="45 分钟" />
              <el-option :value="60" label="60 分钟" />
              <el-option :value="90" label="90 分钟" />
              <el-option :value="120" label="120 分钟" />
            </el-select>
          </div>
        </el-form-item>
        <el-form-item label="原因">
          <el-input v-model="editForm.reason" placeholder="可选，会写入变更记录" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="editDialog = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="submitEdit">保存</el-button>
      </template>
    </el-dialog>

    <el-drawer v-model="drawer" :title="drawerTitle" size="420px">
      <div v-if="detailLoading" class="empty">加载中…</div>
      <div v-else-if="activeLesson" class="detail">
        <div class="detail-line">
          <span class="status" :class="activeLesson.status">{{ statusLabel(activeLesson.status) }}</span>
          <span class="muted">{{ typeLabel(activeLesson.lesson_type) }}</span>
        </div>
        <div class="detail-time">
          {{ formatDateTime(activeLesson.starts_at) }} — {{ formatTime(activeLesson.ends_at) }}
        </div>
        <div class="detail-meta">
          <span v-if="activeLesson.location">地点：{{ locationLabel(activeLesson.location) }}</span>
          <span v-if="activeLesson.original_lesson_id">补课来源：#{{ activeLesson.original_lesson_id }}</span>
          <span v-if="activeLesson.note">备注：{{ activeLesson.note }}</span>
        </div>

        <div class="detail-actions">
          <button
            v-if="activeLesson.status === 'scheduled'"
            class="mini primary"
            @click="markCompleted"
          >标记完成</button>
          <button
            v-if="activeLesson.status === 'scheduled'"
            class="mini"
            @click="markLeave"
          >记请假</button>
          <button
            v-if="activeLesson.status === 'scheduled'"
            class="mini"
            @click="cancelLesson"
          >取消课程</button>
          <button
            v-if="activeLesson.status !== 'completed'"
            class="mini"
            @click="openEdit('reschedule')"
          >调课</button>
          <button
            v-if="activeLesson.status === 'leave' || activeLesson.status === 'cancelled'"
            class="mini primary"
            @click="openEdit('makeup')"
          >安排补课</button>
        </div>

        <h3>本次作业</h3>
        <div v-if="!activeLesson.assignments?.length" class="muted small">还没有关联作业。</div>
        <div v-for="item in activeLesson.assignments" :key="item.id" class="assign-row">
          <div>
            <div class="name">{{ item.title }}</div>
            <div class="sub">{{ item.target_count }} 词 · {{ assignmentStatusLabel(item.status) }}</div>
          </div>
          <span class="muted small">{{ item.due_at || '不限截止' }}</span>
        </div>
        <div class="assign-form">
          <el-select v-model="assignForm.word_list_id" placeholder="选择词表" class="full">
            <el-option
              v-for="list in wordLists"
              :key="list.id"
              :label="`${list.title}（${list.word_count} 词）`"
              :value="list.id"
            />
          </el-select>
          <el-date-picker v-model="assignForm.due_at" type="date" value-format="YYYY-MM-DD" placeholder="截止日期" class="full" />
          <button class="mini primary" :disabled="assignSaving" @click="submitAssign">
            {{ assignSaving ? '布置中…' : '布置作业' }}
          </button>
        </div>

        <h3>练习情况</h3>
        <div class="stats">
          <div><b>{{ activeLesson.session_stats?.sessions || 0 }}</b><span>练习次数</span></div>
          <div><b>{{ activeLesson.session_stats?.answered || 0 }}</b><span>答题数</span></div>
          <div><b>{{ percent(activeLesson.session_stats?.accuracy) }}%</b><span>正确率</span></div>
        </div>

        <h3>变更记录</h3>
        <div v-if="!activeLesson.changes?.length" class="muted small">暂无变更。</div>
        <div v-for="change in activeLesson.changes" :key="change.id" class="change-row">
          <div class="change-head">
            <b>{{ changeLabel(change.change_type) }}</b>
            <span class="muted small">{{ change.created_at.slice(0, 16).replace('T', ' ') }}</span>
          </div>
          <div class="sub">
            <span v-if="change.old_starts_at">
              {{ formatDateTime(change.old_starts_at) }} → {{ formatDateTime(change.new_starts_at) }}
            </span>
            <span v-else-if="change.new_starts_at">
              {{ formatDateTime(change.new_starts_at) }}
            </span>
            <span v-if="change.reason"> · {{ change.reason }}</span>
          </div>
        </div>
      </div>
    </el-drawer>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import StaffTabs from '../components/StaffTabs.vue'
import {
  createAssignment,
  createLesson,
  createMakeup,
  getLesson,
  getTeacherSchedule,
  getTeacherStudents,
  getWordLists,
  updateLesson
} from '../api'

const pad = (value) => String(value).padStart(2, '0')
const fmtDate = (date) => `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
const addDays = (date, days) => {
  const next = new Date(date)
  next.setDate(next.getDate() + days)
  return next
}
const mondayOf = (date) => {
  const copy = new Date(date)
  const offset = (copy.getDay() + 6) % 7
  copy.setDate(copy.getDate() - offset)
  copy.setHours(0, 0, 0, 0)
  return copy
}

const hours = Array.from({ length: 17 }, (_, index) => index + 6)
const weekStart = ref(mondayOf(new Date()))
const view = ref(window.matchMedia('(max-width: 860px)').matches ? 'day' : 'week')
const lessons = ref([])
const students = ref([])
const loading = ref(false)
const studentFilter = ref(null)
const saving = ref(false)

const weekDays = computed(() => {
  const dow = ['周一', '周二', '周三', '周四', '周五', '周六', '周日']
  return Array.from({ length: 7 }, (_, index) => {
    const date = addDays(weekStart.value, index)
    return {
      key: fmtDate(date),
      dow: dow[index],
      label: `${date.getMonth() + 1}/${date.getDate()}`
    }
  })
})
const todayKey = fmtDate(new Date())
const rangeLabel = computed(() => `${fmtDate(weekStart.value)} ~ ${fmtDate(addDays(weekStart.value, 6))}`)

const shiftWeek = (offset) => {
  weekStart.value = addDays(weekStart.value, offset * 7)
  load()
}
const gotoThisWeek = () => {
  weekStart.value = mondayOf(new Date())
  load()
}

const dayOf = (lesson) => (lesson.starts_at || '').slice(0, 10)
const timeRange = (lesson) =>
  `${(lesson.starts_at || '').slice(11, 16)} - ${(lesson.ends_at || '').slice(11, 16)}`
const lessonsAt = (dayKey, hour) =>
  lessons.value.filter((lesson) => dayOf(lesson) === dayKey && Number(lesson.starts_at.slice(11, 13)) === hour)
const dayLessons = (dayKey) => lessons.value.filter((lesson) => dayOf(lesson) === dayKey)

const statusLabel = (status) => ({
  scheduled: '已排课',
  completed: '已完成',
  leave: '请假',
  cancelled: '已取消'
}[status] || status)
const typeLabel = (type) => ({ regular: '常规课', makeup: '补课', trial: '试听课' }[type] || type)
const locationLabel = (value) => ({ online: '线上', offline: '线下' }[value] || value)
const changeLabel = (type) => ({
  reschedule: '调课',
  cancel: '取消',
  leave: '请假',
  complete: '完成',
  makeup_link: '补课关联',
  note: '信息更新'
}[type] || type)
const assignmentStatusLabel = (status) => ({
  assigned: '待开始',
  in_progress: '进行中',
  completed: '已完成',
  cancelled: '已取消'
}[status] || status)
const percent = (value) => Math.round((value || 0) * 100)

const formatDateTime = (value) => {
  if (!value) return ''
  const text = value.length > 16 ? value.slice(0, 16) : value
  return text.replace('T', ' ')
}
const formatTime = (value) => (value || '').slice(11, 16)

const load = async () => {
  loading.value = true
  try {
    const params = {
      from: fmtDate(weekStart.value),
      to: fmtDate(addDays(weekStart.value, 6))
    }
    if (studentFilter.value) params.student_id = studentFilter.value
    const { data } = await getTeacherSchedule(params)
    lessons.value = data.items || []
  } catch (error) {
    ElMessage.error(error?.response?.data?.detail || '加载课表失败')
  } finally {
    loading.value = false
  }
}

const loadStudents = async () => {
  try {
    const { data } = await getTeacherStudents()
    students.value = data.items || []
  } catch (error) {
    ElMessage.error(error?.response?.data?.detail || '加载学生失败')
  }
}

// ---------------- create / edit ----------------
const createDialog = ref(false)
const createForm = reactive({
  student_id: null,
  date: fmtDate(new Date()),
  start: '15:00',
  duration: 60,
  lesson_type: 'regular',
  location: 'online',
  note: ''
})

const openCreate = (dayKey, hour) => {
  createForm.student_id = studentFilter.value || students.value[0]?.id || null
  createForm.date = dayKey || fmtDate(new Date())
  createForm.start = `${pad(hour ?? 15)}:00`
  createForm.duration = 60
  createForm.lesson_type = 'regular'
  createForm.location = 'online'
  createForm.note = ''
  createDialog.value = true
}

const endTime = (start, minutes) => {
  const [hour, minute] = start.split(':').map(Number)
  const total = hour * 60 + minute + minutes
  return `${pad(Math.floor(total / 60) % 24)}:${pad(total % 60)}`
}

const submitCreate = async () => {
  if (!createForm.student_id) {
    ElMessage.warning('请选择学生')
    return
  }
  saving.value = true
  try {
    await createLesson({
      student_id: createForm.student_id,
      starts_at: `${createForm.date}T${createForm.start}:00`,
      ends_at: `${createForm.date}T${endTime(createForm.start, createForm.duration)}:00`,
      lesson_type: createForm.lesson_type,
      location: createForm.location,
      note: createForm.note
    })
    createDialog.value = false
    ElMessage.success('课程已创建')
    await load()
  } catch (error) {
    const detail = error?.response?.data?.detail
    if (detail && typeof detail === 'object') {
      ElMessage.error(`${detail.message}（${formatDateTime(detail.starts_at)} - ${formatTime(detail.ends_at)}）`)
    } else {
      ElMessage.error(detail || '创建失败')
    }
  } finally {
    saving.value = false
  }
}

const editDialog = ref(false)
const editMode = ref('reschedule')
const editForm = reactive({ date: '', start: '15:00', duration: 60, reason: '' })

const openEdit = (mode) => {
  if (!activeLesson.value) return
  editMode.value = mode
  editForm.date = dayOf(activeLesson.value)
  editForm.start = (activeLesson.value.starts_at || '').slice(11, 16)
  editForm.duration = mode === 'makeup' ? 60 : durationMinutes(activeLesson.value)
  editForm.reason = ''
  editDialog.value = true
}

const durationMinutes = (lesson) => {
  const start = new Date(lesson.starts_at)
  const end = new Date(lesson.ends_at)
  return Math.max(15, Math.round((end - start) / 60000))
}

const submitEdit = async () => {
  if (!activeLesson.value) return
  saving.value = true
  const payload = {
    starts_at: `${editForm.date}T${editForm.start}:00`,
    ends_at: `${editForm.date}T${endTime(editForm.start, editForm.duration)}:00`,
    reason: editForm.reason
  }
  try {
    if (editMode.value === 'makeup') {
      await createMakeup(activeLesson.value.id, payload)
      ElMessage.success('补课已创建')
    } else {
      await updateLesson(activeLesson.value.id, payload)
      ElMessage.success('调课成功')
    }
    editDialog.value = false
    await load()
    await openDetail(activeLesson.value)
  } catch (error) {
    const detail = error?.response?.data?.detail
    if (detail && typeof detail === 'object') {
      ElMessage.error(`${detail.message}（${formatDateTime(detail.starts_at)}）`)
    } else {
      ElMessage.error(detail || '保存失败')
    }
  } finally {
    saving.value = false
  }
}

// ---------------- status ----------------
const changeStatus = async (status, reason) => {
  try {
    await updateLesson(activeLesson.value.id, { status, reason: reason || '' })
    ElMessage.success('状态已更新')
    await load()
    await openDetail(activeLesson.value)
  } catch (error) {
    ElMessage.error(error?.response?.data?.detail || '更新失败')
  }
}

const markCompleted = async () => {
  try {
    await ElMessageBox.confirm('确认这节课已完成？', '标记完成', { type: 'warning' })
  } catch {
    return
  }
  await changeStatus('completed')
}

const markLeave = async () => {
  let reason = ''
  try {
    const result = await ElMessageBox.prompt('可填写请假原因', '记请假', {
      inputPlaceholder: '如：学生生病',
      confirmButtonText: '确认',
      cancelButtonText: '取消'
    })
    reason = result.value || ''
  } catch {
    return
  }
  await changeStatus('leave', reason)
}

const cancelLesson = async () => {
  let reason = ''
  try {
    const result = await ElMessageBox.prompt('可填写取消原因', '取消课程', {
      inputPlaceholder: '可选',
      confirmButtonText: '确认取消',
      cancelButtonText: '返回'
    })
    reason = result.value || ''
  } catch {
    return
  }
  await changeStatus('cancelled', reason)
}

// ---------------- detail drawer ----------------
const drawer = ref(false)
const activeLesson = ref(null)
const detailLoading = ref(false)
const wordLists = ref([])
const assignForm = reactive({ word_list_id: null, due_at: '' })
const assignSaving = ref(false)

const drawerTitle = computed(() => {
  if (!activeLesson.value) return '课程详情'
  return activeLesson.value.student_name || `学生 #${activeLesson.value.student_id}`
})

const openDetail = async (lesson) => {
  drawer.value = true
  detailLoading.value = true
  activeLesson.value = lesson
  assignForm.word_list_id = null
  assignForm.due_at = ''
  try {
    const { data } = await getLesson(lesson.id)
    activeLesson.value = data
  } catch (error) {
    ElMessage.error(error?.response?.data?.detail || '加载课程详情失败')
  } finally {
    detailLoading.value = false
  }
  if (!wordLists.value.length) {
    try {
      const { data } = await getWordLists()
      wordLists.value = data || []
    } catch {
      /* 忽略词表加载失败 */
    }
  }
}

const submitAssign = async () => {
  if (!assignForm.word_list_id) {
    ElMessage.warning('请选择词表')
    return
  }
  assignSaving.value = true
  try {
    await createAssignment({
      student_id: activeLesson.value.student_id,
      word_list_id: assignForm.word_list_id,
      lesson_id: activeLesson.value.id,
      due_at: assignForm.due_at || ''
    })
    ElMessage.success('作业已布置')
    assignForm.word_list_id = null
    assignForm.due_at = ''
    await openDetail(activeLesson.value)
    await load()
  } catch (error) {
    ElMessage.error(error?.response?.data?.detail || '布置失败')
  } finally {
    assignSaving.value = false
  }
}

onMounted(() => {
  loadStudents()
  load()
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

h3 {
  margin: 20px 0 8px;
  font-size: 13.5px;
  color: var(--ink);
}

.muted {
  color: var(--muted);
  font-size: 12.5px;
}

.small {
  font-size: 11.5px;
}

.panel {
  margin-bottom: 16px;
  padding: 16px;
  background: var(--card);
  border: 1px solid var(--soft);
  border-radius: 14px;
  box-shadow: var(--shadow-soft);
}

.toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 14px;
}

.toolbar-right {
  display: flex;
  align-items: center;
  gap: 10px;
}

.week-nav {
  display: flex;
  align-items: center;
  gap: 6px;
}

.range {
  margin-left: 8px;
  color: var(--muted);
  font-size: 12.5px;
  font-weight: 600;
}

.view-switch {
  display: flex;
  gap: 4px;
}

.empty {
  padding: 36px 12px;
  text-align: center;
  color: var(--muted);
  font-size: 13px;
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

.mini.active {
  border-color: transparent;
  background: var(--accent);
  color: #fff;
}

/* week grid */
.week-wrap {
  overflow-x: auto;
}

.week {
  min-width: 760px;
  display: grid;
  grid-template-columns: 56px repeat(7, minmax(0, 1fr));
  border: 1px solid var(--soft);
  border-radius: 12px;
  overflow: hidden;
}

.corner,
.day-head,
.time-cell,
.cell {
  border-right: 1px solid var(--soft);
  border-bottom: 1px solid var(--soft);
}

.day-head {
  padding: 8px 6px;
  text-align: center;
  background: var(--hover);
}

.day-head.today {
  background: var(--accent-soft);
}

.dow {
  display: block;
  color: var(--muted);
  font-size: 10.5px;
}

.dnum {
  display: block;
  color: var(--ink);
  font-size: 12.5px;
  font-weight: 700;
}

.time-cell {
  padding: 6px 4px;
  text-align: right;
  color: var(--muted);
  font-size: 10.5px;
  background: var(--hover);
}

.cell {
  min-height: 54px;
  padding: 3px;
  cursor: pointer;
}

.cell:hover {
  background: var(--hover);
}

.lesson-card {
  display: flex;
  flex-direction: column;
  gap: 1px;
  width: 100%;
  margin-bottom: 3px;
  padding: 5px 7px;
  border: none;
  border-left: 3px solid var(--accent);
  border-radius: 7px;
  background: var(--accent-soft);
  color: var(--ink);
  font-family: inherit;
  text-align: left;
  cursor: pointer;
}

.lesson-card.completed {
  border-left-color: #2ea043;
  background: rgba(46, 160, 67, 0.12);
}

.lesson-card.leave {
  border-left-color: #d29922;
  background: rgba(210, 153, 34, 0.14);
}

.lesson-card.cancelled {
  border-left-color: var(--muted);
  background: var(--hover);
  opacity: 0.75;
}

.lesson-time {
  font-size: 10.5px;
  font-weight: 700;
}

.lesson-name {
  font-size: 12px;
  font-weight: 700;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.lesson-meta {
  color: var(--muted);
  font-size: 10px;
}

/* day list */
.day-list {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.day-title {
  margin-bottom: 6px;
  color: var(--zh);
  font-size: 12.5px;
  font-weight: 700;
}

.day-title.today {
  color: var(--accent);
}

.day-empty {
  color: var(--muted);
  font-size: 12px;
  padding: 6px 0;
}

.record {
  display: flex;
  gap: 14px;
  padding: 12px;
  margin-bottom: 8px;
  border: 1px solid var(--soft);
  border-radius: 12px;
  background: var(--card);
  cursor: pointer;
}

.record:hover {
  border-color: var(--accent);
}

.record-time {
  min-width: 92px;
}

.record-time .time {
  font-size: 13px;
  font-weight: 700;
  color: var(--ink);
}

.record-main {
  flex: 1;
}

.record-title {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  font-weight: 700;
  color: var(--ink);
}

.record-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: 4px;
  color: var(--muted);
  font-size: 11.5px;
}

.status {
  padding: 2px 9px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 700;
  background: var(--hover);
  color: var(--muted);
}

.status.scheduled {
  background: var(--accent-soft);
  color: var(--accent);
}

.status.completed {
  background: rgba(46, 160, 67, 0.12);
  color: #2ea043;
}

.status.leave {
  background: rgba(210, 153, 34, 0.14);
  color: #b9820b;
}

/* drawer */
.detail-line {
  display: flex;
  align-items: center;
  gap: 8px;
}

.detail-time {
  margin-top: 10px;
  font-size: 15px;
  font-weight: 700;
  color: var(--ink);
}

.detail-meta {
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin-top: 8px;
  color: var(--muted);
  font-size: 12px;
}

.detail-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 16px;
}

.assign-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 8px 0;
  border-bottom: 1px solid var(--soft);
}

.assign-row .name {
  font-size: 12.5px;
  font-weight: 600;
  color: var(--ink);
}

.assign-row .sub {
  color: var(--muted);
  font-size: 11px;
}

.assign-form {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-top: 10px;
}

.stats {
  display: flex;
  gap: 18px;
}

.stats div {
  display: flex;
  flex-direction: column;
  color: var(--muted);
  font-size: 11px;
}

.stats b {
  color: var(--ink);
  font-size: 16px;
}

.change-row {
  padding: 8px 0;
  border-bottom: 1px dashed var(--soft);
}

.change-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 12.5px;
  color: var(--ink);
}

.change-row .sub {
  margin-top: 3px;
  color: var(--muted);
  font-size: 11.5px;
}

.inline {
  display: flex;
  gap: 8px;
  width: 100%;
}

.full {
  width: 100%;
}

.duration {
  width: 120px;
  flex: 0 0 auto;
}

@media (max-width: 860px) {
  .head {
    flex-direction: column;
    align-items: flex-start;
  }

  .toolbar-right {
    width: 100%;
  }

  .filter-select {
    flex: 1;
  }
}

</style>
