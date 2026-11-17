<template>
  <div class="page">
    <header class="head">
      <div>
        <div class="kicker">PRACTICE · HISTORY</div>
        <h1>练习历史</h1>
        <div class="muted">完成、放弃与中断的练习都会保留在这里</div>
      </div>
      <button class="btn primary" @click="$router.push('/quiz')">去练习</button>
    </header>

    <section class="panel filters">
      <el-select v-model="filters.status" class="filter-select" @change="reload">
        <el-option label="全部状态" value="" />
        <el-option label="已完成" value="completed" />
        <el-option label="已放弃" value="abandoned" />
        <el-option label="中断未完成" value="interrupted" />
      </el-select>
      <el-select v-model="filters.mode" class="filter-select" @change="reload">
        <el-option label="全部模式" value="" />
        <el-option label="混合" value="mix" />
        <el-option label="英→中" value="en2zh" />
        <el-option label="中→英" value="zh2en" />
      </el-select>
      <el-date-picker
        v-model="filters.range"
        type="daterange"
        value-format="YYYY-MM-DD"
        start-placeholder="开始日期"
        end-placeholder="结束日期"
        class="date-range"
        @change="reload"
      />
    </section>

    <div v-if="loading" class="empty">加载中…</div>
    <div v-else-if="!items.length" class="empty">
      还没有练习记录，去完成一次翻译练习吧。
    </div>
    <section v-else class="list">
      <article v-for="item in items" :key="item.id" class="record" @click="open(item)">
        <div class="record-main">
          <div class="record-title">
            <span class="status" :class="item.status">{{ statusLabel(item.status) }}</span>
            <span class="mode">{{ modeLabel(item.mode) }}</span>
            <span class="time">{{ item.started_at }}</span>
          </div>
          <div class="record-meta">
            <span>{{ sourceText(item.sources) }}</span>
            <span>题量 {{ item.question_count }}</span>
            <span>已答 {{ item.answered_count }}</span>
            <span>答对 {{ item.correct_count }}</span>
            <span>用时 {{ durationText(item.duration_seconds) }}</span>
          </div>
        </div>
        <div class="record-side">
          <div class="accuracy">{{ Math.round((item.accuracy || 0) * 100) }}%</div>
          <div class="accuracy-label">正确率</div>
          <div class="record-actions" @click.stop>
            <button v-if="item.is_active" class="mini primary" @click="$router.push('/quiz')">继续</button>
            <button class="mini danger" @click="remove(item)">删除</button>
          </div>
        </div>
      </article>
    </section>

    <div v-if="total > pageSize" class="pager">
      <el-pagination
        v-model:current-page="page"
        :page-size="pageSize"
        :total="total"
        layout="prev, pager, next"
        @current-change="load"
      />
    </div>
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { getPracticeSessions, deletePracticeSession } from '../api'

const router = useRouter()

const items = ref([])
const total = ref(0)
const page = ref(1)
const pageSize = 20
const loading = ref(false)
const filters = ref({ status: '', mode: '', range: null })

const statusLabel = (status) => ({
  completed: '已完成',
  abandoned: '已放弃',
  interrupted: '中断未完成'
}[status] || status)

const modeLabel = (mode) => ({
  mix: '混合',
  en2zh: '英→中',
  zh2en: '中→英'
}[mode] || mode)

const sourceText = (sources) => (
  Array.isArray(sources) && sources.length ? sources.join('、') : '全部文件'
)

const durationText = (seconds) => {
  const total = Number(seconds) || 0
  const minutes = Math.floor(total / 60)
  const rest = total % 60
  return minutes > 0 ? `${minutes} 分 ${String(rest).padStart(2, '0')} 秒` : `${rest} 秒`
}

const load = async () => {
  loading.value = true
  try {
    const params = { page: page.value, page_size: pageSize }
    if (filters.value.status) params.status = filters.value.status
    if (filters.value.mode) params.mode = filters.value.mode
    if (Array.isArray(filters.value.range) && filters.value.range.length === 2) {
      params.from = filters.value.range[0]
      params.to = filters.value.range[1]
    }
    const { data } = await getPracticeSessions(params)
    items.value = data.items
    total.value = data.total
  } catch (error) {
    ElMessage.error(error?.response?.data?.detail || '加载练习历史失败')
  } finally {
    loading.value = false
  }
}

const reload = () => {
  page.value = 1
  load()
}

const open = (item) => router.push(`/history/${item.id}`)

const remove = async (item) => {
  try {
    await ElMessageBox.confirm(
      '删除后无法恢复，且不会影响错题本。确定删除这条练习记录吗？',
      '删除记录',
      { confirmButtonText: '删除', cancelButtonText: '取消', type: 'warning' }
    )
  } catch {
    return
  }
  try {
    await deletePracticeSession(item.id)
    ElMessage.success('已删除')
    if (items.value.length === 1 && page.value > 1) page.value -= 1
    load()
  } catch (error) {
    ElMessage.error(error?.response?.data?.detail || '删除失败')
  }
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

.panel {
  background: var(--card);
  border: 1px solid var(--soft);
  border-radius: 14px;
  box-shadow: var(--shadow-soft);
}

.filters {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  padding: 14px;
  margin-bottom: 16px;
}

.date-range {
  width: 260px;
}

.list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.record {
  display: flex;
  justify-content: space-between;
  gap: 18px;
  padding: 16px 18px;
  border: 1px solid var(--soft);
  border-radius: 14px;
  background: var(--card);
  box-shadow: var(--shadow-soft);
  cursor: pointer;
  transition: 0.16s;
}

.record:hover {
  border-color: var(--accent);
  transform: translateY(-1px);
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

.status.completed {
  background: rgba(46, 160, 67, 0.12);
  color: #2ea043;
}

.status.abandoned {
  background: var(--accent-soft);
  color: var(--accent);
}

.status.interrupted {
  background: rgba(79, 107, 237, 0.12);
  color: var(--accent-2);
}

.mode {
  font-size: 13px;
  font-weight: 700;
  color: var(--ink);
}

.time {
  color: var(--muted);
  font-size: 12px;
}

.record-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 14px;
  margin-top: 9px;
  color: var(--muted);
  font-size: 12px;
}

.record-side {
  flex: 0 0 auto;
  text-align: right;
}

.accuracy {
  font-size: 22px;
  font-weight: 800;
  color: var(--ink);
}

.accuracy-label {
  color: var(--muted);
  font-size: 11px;
}

.record-actions {
  display: flex;
  justify-content: flex-end;
  gap: 6px;
  margin-top: 9px;
}

.mini {
  padding: 4px 10px;
  border: 1px solid var(--soft);
  border-radius: 999px;
  background: var(--card);
  color: var(--zh);
  font-size: 11.5px;
  cursor: pointer;
  font-family: inherit;
}

.mini.primary {
  border-color: var(--accent);
  color: var(--accent);
}

.mini.danger:hover {
  border-color: #d33;
  color: #d33;
}

.empty {
  padding: 48px 20px;
  text-align: center;
  color: var(--muted);
  font-size: 13px;
  border: 1px dashed var(--soft);
  border-radius: 14px;
  background: var(--card);
}

.pager {
  display: flex;
  justify-content: center;
  margin-top: 18px;
}

@media (max-width: 720px) {
  .head {
    flex-direction: column;
    align-items: flex-start;
  }

  .date-range {
    width: 100%;
  }

  .record {
    flex-direction: column;
  }

  .record-side {
    display: flex;
    align-items: center;
    justify-content: space-between;
    text-align: left;
  }

  .record-actions {
    margin-top: 0;
  }
}
</style>
