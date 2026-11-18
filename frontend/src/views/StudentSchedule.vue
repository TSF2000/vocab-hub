<template>
  <div class="page">
    <header class="head">
      <div>
        <div class="kicker">MY SCHEDULE</div>
        <h1>我的课表</h1>
        <div class="muted">只读查看，如需调课或请假请联系老师</div>
      </div>
      <div class="week-nav">
        <button class="mini" @click="shiftWeek(-1)">上一周</button>
        <button class="mini" @click="gotoThisWeek">本周</button>
        <button class="mini" @click="shiftWeek(1)">下一周</button>
      </div>
    </header>

    <section class="panel">
      <div class="range">{{ rangeLabel }}</div>
      <div v-if="loading" class="empty">加载中…</div>
      <div v-else-if="!lessons.length" class="empty">这一周没有安排课程。</div>
      <div v-else class="list">
        <section v-for="day in days" :key="day.key" class="day">
          <div class="day-title" :class="{ today: day.key === todayKey }">
            {{ day.dow }} · {{ day.label }}
          </div>
          <div v-if="!dayLessons(day.key).length" class="day-empty">无课程</div>
          <article
            v-for="lesson in dayLessons(day.key)"
            :key="lesson.id"
            class="record"
            :class="lesson.status"
          >
            <div class="record-time">
              <div class="time">{{ timeRange(lesson) }}</div>
              <span class="status" :class="lesson.status">{{ statusLabel(lesson.status) }}</span>
            </div>
            <div class="record-main">
              <div class="record-title">
                {{ typeLabel(lesson.lesson_type) }}
                <span v-if="lesson.assignment_count" class="badge">作业 {{ lesson.assignment_count }}</span>
              </div>
              <div class="record-meta">
                <span v-if="lesson.location">{{ locationLabel(lesson.location) }}</span>
                <span v-if="lesson.note">{{ lesson.note }}</span>
                <span v-if="lesson.teacher_id">老师 #{{ lesson.teacher_id }}</span>
              </div>
            </div>
          </article>
        </section>
      </div>
    </section>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { getStudentSchedule } from '../api'

const pad = (value) => String(value).padStart(2, '0')
const fmtDate = (date) => `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
const addDays = (date, days) => {
  const next = new Date(date)
  next.setDate(next.getDate() + days)
  return next
}
const mondayOf = (date) => {
  const copy = new Date(date)
  copy.setDate(copy.getDate() - ((copy.getDay() + 6) % 7))
  copy.setHours(0, 0, 0, 0)
  return copy
}

const weekStart = ref(mondayOf(new Date()))
const lessons = ref([])
const loading = ref(false)
const todayKey = fmtDate(new Date())

const days = computed(() => {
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
const rangeLabel = computed(
  () => `${fmtDate(weekStart.value)} ~ ${fmtDate(addDays(weekStart.value, 6))}`
)

const dayOf = (lesson) => (lesson.starts_at || '').slice(0, 10)
const timeRange = (lesson) =>
  `${(lesson.starts_at || '').slice(11, 16)} - ${(lesson.ends_at || '').slice(11, 16)}`
const dayLessons = (key) => lessons.value.filter((lesson) => dayOf(lesson) === key)
const statusLabel = (status) => ({
  scheduled: '已排课',
  completed: '已完成',
  leave: '请假',
  cancelled: '已取消'
}[status] || status)
const typeLabel = (type) => ({ regular: '常规课', makeup: '补课', trial: '试听课' }[type] || type)
const locationLabel = (value) => ({ online: '线上', offline: '线下' }[value] || value)

const load = async () => {
  loading.value = true
  try {
    const { data } = await getStudentSchedule({
      from: fmtDate(weekStart.value),
      to: fmtDate(addDays(weekStart.value, 6))
    })
    lessons.value = data.items || []
  } catch (error) {
    ElMessage.error(error?.response?.data?.detail || '加载课表失败')
  } finally {
    loading.value = false
  }
}

const shiftWeek = (offset) => {
  weekStart.value = addDays(weekStart.value, offset * 7)
  load()
}
const gotoThisWeek = () => {
  weekStart.value = mondayOf(new Date())
  load()
}

onMounted(load)
</script>

<style scoped>
.page {
  max-width: 820px;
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

.week-nav {
  display: flex;
  gap: 6px;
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

.range {
  margin-bottom: 12px;
  color: var(--muted);
  font-size: 12.5px;
  font-weight: 600;
}

.empty {
  padding: 36px 12px;
  text-align: center;
  color: var(--muted);
  font-size: 13px;
}

.list {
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
  padding: 4px 0;
}

.record {
  display: flex;
  gap: 14px;
  padding: 12px;
  margin-bottom: 8px;
  border: 1px solid var(--soft);
  border-left: 3px solid var(--accent);
  border-radius: 12px;
  background: var(--card);
}

.record.completed {
  border-left-color: #2ea043;
}

.record.leave {
  border-left-color: #d29922;
}

.record.cancelled {
  border-left-color: var(--muted);
  opacity: 0.7;
}

.record-time {
  min-width: 104px;
  display: flex;
  flex-direction: column;
  gap: 5px;
  align-items: flex-start;
}

.record-time .time {
  font-size: 13px;
  font-weight: 700;
  color: var(--ink);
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

.badge {
  padding: 1px 8px;
  border-radius: 999px;
  background: var(--accent-soft);
  color: var(--accent);
  font-size: 10.5px;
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

.mini {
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

@media (max-width: 720px) {
  .head {
    flex-direction: column;
    align-items: flex-start;
  }
}
</style>
