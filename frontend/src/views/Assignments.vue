<template>
  <div class="page">
    <header class="head">
      <div>
        <div class="kicker">ASSIGNMENTS</div>
        <h1>我的作业</h1>
        <div class="muted">老师布置的词表作业会显示在这里，完成后进度会自动累计</div>
      </div>
      <button class="btn primary" @click="$router.push('/quiz')">自由练习</button>
    </header>

    <div v-if="loading" class="empty">加载中…</div>
    <div v-else-if="!items.length" class="empty">暂时没有作业，先自由练习吧。</div>
    <section v-else class="list">
      <article v-for="item in items" :key="item.id" class="record">
        <div class="record-main">
          <div class="record-title">
            <span class="status" :class="item.status">{{ statusLabel(item.status) }}</span>
            <span class="title">{{ item.title }}</span>
          </div>
          <div class="record-meta">
            <span>{{ item.word_list_title || '词表' }}</span>
            <span>形式：{{ modeLabel(item.mode) }}</span>
            <span>共 {{ item.target_count }} 词</span>
            <span v-if="item.start_at">开始 {{ item.start_at }}</span>
            <span v-else>立即开始</span>
            <span v-if="item.due_at">截止 {{ item.due_at }}</span>
            <span v-else>不限截止时间</span>
          </div>
          <div v-if="item.note" class="note">{{ item.note }}</div>
        </div>
        <div class="record-side">
          <div class="progress-text">
            {{ item.completed_count }} / {{ item.target_count }}
          </div>
          <el-progress
            :percentage="percent(item)"
            :stroke-width="8"
            :show-text="false"
            class="progress"
          />
          <button
            v-if="item.status === 'assigned' || item.status === 'in_progress'"
            class="btn primary"
            :disabled="!canStart(item)"
            @click="start(item)"
          >
            {{ !canStart(item) ? '未到开始时间' : (item.completed_count ? '继续练习' : '开始练习') }}
          </button>
        </div>
      </article>
    </section>
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { getMyAssignments } from '../api'
import { modeLabel } from '../constants/practice'

const router = useRouter()
const items = ref([])
const loading = ref(false)

const statusLabel = (status) => ({
  assigned: '待开始',
  in_progress: '进行中',
  completed: '已完成',
  cancelled: '已取消'
}[status] || status)

const percent = (item) => {
  if (!item.target_count) return 0
  return Math.min(100, Math.round((item.completed_count / item.target_count) * 100))
}

const canStart = (item) => {
  if (!item.start_at) return true
  const start = new Date(item.start_at.replace(' ', 'T')).getTime()
  return Number.isNaN(start) || Date.now() >= start
}

const load = async () => {
  loading.value = true
  try {
    const { data } = await getMyAssignments()
    items.value = data.items || []
  } catch (error) {
    ElMessage.error(error?.response?.data?.detail || '加载作业失败')
  } finally {
    loading.value = false
  }
}

const start = (item) => {
  router.push({ path: '/quiz', query: { assignment: item.id } })
}

onMounted(load)
</script>

<style scoped>
.page {
  max-width: 980px;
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

.empty {
  padding: 48px 20px;
  text-align: center;
  color: var(--muted);
  font-size: 13px;
  background: var(--card);
  border: 1px solid var(--soft);
  border-radius: 14px;
}

.list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.record {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 18px;
  padding: 16px 18px;
  border: 1px solid var(--soft);
  border-radius: 14px;
  background: var(--card);
  box-shadow: var(--shadow-soft);
}

.record-title {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 9px;
}

.status {
  padding: 2px 9px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 700;
  background: var(--hover);
  color: var(--muted);
}

.status.in_progress {
  background: rgba(79, 107, 237, 0.12);
  color: var(--accent-2);
}

.status.completed {
  background: rgba(46, 160, 67, 0.12);
  color: #2ea043;
}

.title {
  font-size: 14px;
  font-weight: 700;
  color: var(--ink);
}

.record-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: 6px;
  color: var(--muted);
  font-size: 12px;
}

.note {
  margin-top: 6px;
  color: var(--zh);
  font-size: 12.5px;
}

.record-side {
  flex: 0 0 180px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  align-items: stretch;
}

.progress-text {
  font-size: 16px;
  font-weight: 800;
  color: var(--ink);
  text-align: right;
}

.progress {
  width: 100%;
}

.btn {
  border: none;
  border-radius: 999px;
  padding: 8px 16px;
  font-size: 12.5px;
  font-weight: 700;
  font-family: inherit;
  cursor: pointer;
}

.btn.primary {
  background: var(--accent);
  color: #fff;
}

.btn.primary:hover {
  opacity: 0.9;
}

.btn:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

@media (max-width: 720px) {
  .head {
    flex-direction: column;
    align-items: flex-start;
  }

  .record {
    flex-direction: column;
    align-items: stretch;
  }

  .record-side {
    flex-basis: auto;
  }

  .progress-text {
    text-align: left;
  }
}
</style>
