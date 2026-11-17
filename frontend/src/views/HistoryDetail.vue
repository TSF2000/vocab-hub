<template>
  <div class="page">
    <button class="back" @click="$router.push('/history')">← 返回练习历史</button>

    <div v-if="loading" class="empty">加载中…</div>
    <div v-else-if="!session" class="empty">记录不存在或已被删除。</div>
    <template v-else>
      <header class="head">
        <div>
          <div class="kicker">PRACTICE · DETAIL</div>
          <h1>
            <span class="status" :class="session.status">{{ statusLabel(session.status) }}</span>
            <span class="mode">{{ modeLabel(session.mode) }}</span>
          </h1>
          <div class="muted">{{ session.started_at }}<template v-if="session.finished_at"> · 结束于 {{ session.finished_at }}</template></div>
        </div>
        <div class="head-actions">
          <button v-if="session.is_active" class="btn primary" @click="$router.push('/quiz')">继续本次练习</button>
          <button class="btn danger" @click="remove">删除记录</button>
        </div>
      </header>

      <section class="summary">
        <div class="stat">
          <div class="stat-value">{{ session.correct_count }}<span>/ {{ session.question_count }}</span></div>
          <div class="stat-label">答对 / 题量</div>
        </div>
        <div class="stat">
          <div class="stat-value">{{ Math.round((session.accuracy || 0) * 100) }}%</div>
          <div class="stat-label">正确率（按已答）</div>
        </div>
        <div class="stat">
          <div class="stat-value">{{ durationText(session.duration_seconds) }}</div>
          <div class="stat-label">有效用时</div>
        </div>
        <div class="stat">
          <div class="stat-value">{{ session.answered_count }}<span>/ {{ session.question_count }}</span></div>
          <div class="stat-label">已答 / 题量</div>
        </div>
        <div class="stat wide">
          <div class="stat-value small">{{ sourceText(session.sources) }}</div>
          <div class="stat-label">词表范围</div>
        </div>
      </section>

      <section class="questions">
        <div class="questions-head">
          <div>题目明细</div>
          <div class="muted">共 {{ questions.length }} 条（含错题重练）</div>
        </div>
        <article
          v-for="question in questions"
          :key="question.position"
          class="question"
          :class="{ unanswered: question.selected_idx === null || question.selected_idx === undefined }"
        >
          <div class="q-index">{{ question.position + 1 }}</div>
          <div class="q-body">
            <div class="q-title">
              <span class="q-word">{{ question.word }}</span>
              <span v-if="question.ipa" class="q-ipa">{{ question.ipa }}</span>
              <button class="speaker" title="朗读单词" @click="playWord(question)">🔊</button>
              <span class="q-type">{{ question.type === 'en2zh' ? '英→中' : '中→英' }}</span>
              <span v-if="question.kind === 'retry'" class="retry-tag">错题重练 · 第 {{ question.retry_no }}/3 次</span>
              <span
                v-if="question.selected_idx !== null && question.selected_idx !== undefined"
                class="result-tag"
                :class="question.is_correct ? 'ok' : 'bad'"
              >{{ question.is_correct ? '正确' : '错误' }}</span>
              <span v-else class="result-tag skip">未作答</span>
            </div>
            <div class="q-cn">{{ question.cn }}</div>
            <div v-if="question.selected_idx !== null && question.selected_idx !== undefined" class="q-answers">
              <span>你的答案：{{ optionText(question, question.selected_idx) }}</span>
              <span v-if="!question.is_correct">正确答案：{{ optionText(question, question.answer_idx) }}</span>
              <span v-if="question.answered_at" class="q-time">{{ question.answered_at }}</span>
            </div>
          </div>
        </article>
      </section>
    </template>
  </div>
</template>

<script setup>
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { getPracticeSession, deletePracticeSession, getWordAudio } from '../api'

const route = useRoute()
const router = useRouter()

const loading = ref(true)
const session = ref(null)
const questions = ref([])
let wordAudio = null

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

const optionText = (question, index) => {
  if (!Number.isInteger(index) || !Array.isArray(question.options)) return '—'
  return question.options[index] ?? '—'
}

const playWord = (question) => {
  if (!question.word_id) return
  if (wordAudio) {
    wordAudio.pause()
    wordAudio.currentTime = 0
  }
  wordAudio = new Audio(getWordAudio(question.word_id))
  wordAudio.play().catch(() => ElMessage.warning('音频加载失败'))
}

const load = async () => {
  loading.value = true
  try {
    const { data } = await getPracticeSession(route.params.id)
    session.value = data.session
    questions.value = data.questions || []
  } catch (error) {
    session.value = null
    if (error?.response?.status !== 404) {
      ElMessage.error(error?.response?.data?.detail || '加载记录失败')
    }
  } finally {
    loading.value = false
  }
}

const remove = async () => {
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
    await deletePracticeSession(session.value.id)
    ElMessage.success('已删除')
    router.push('/history')
  } catch (error) {
    ElMessage.error(error?.response?.data?.detail || '删除失败')
  }
}

onMounted(load)

onBeforeUnmount(() => {
  if (wordAudio) {
    wordAudio.pause()
    wordAudio.currentTime = 0
  }
})
</script>

<style scoped>
.page {
  max-width: 980px;
  margin: 0 auto;
  padding: 28px 18px 80px;
}

.back {
  border: none;
  background: transparent;
  color: var(--muted);
  font-size: 12.5px;
  cursor: pointer;
  padding: 0;
  margin-bottom: 14px;
  font-family: inherit;
}

.back:hover {
  color: var(--accent);
}

.head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 20px;
  margin-bottom: 16px;
}

.kicker {
  font-size: 11px;
  letter-spacing: 0.22em;
  color: var(--accent);
  font-weight: 700;
}

h1 {
  display: flex;
  align-items: center;
  gap: 10px;
  margin: 8px 0 6px;
  font-size: 24px;
}

.status {
  padding: 3px 10px;
  border-radius: 999px;
  font-size: 12px;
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
  color: var(--ink);
  font-size: 18px;
  font-weight: 800;
}

.muted {
  color: var(--muted);
  font-size: 12.5px;
}

.head-actions {
  display: flex;
  gap: 8px;
}

.btn.danger {
  border-color: rgba(211, 51, 51, 0.4);
  color: #d33;
  background: transparent;
}

.summary {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
  margin-bottom: 18px;
}

.stat {
  padding: 14px 16px;
  border: 1px solid var(--soft);
  border-radius: 14px;
  background: var(--card);
  box-shadow: var(--shadow-soft);
}

.stat.wide {
  grid-column: span 4;
}

.stat-value {
  font-size: 22px;
  font-weight: 800;
  color: var(--ink);
}

.stat-value span {
  font-size: 13px;
  font-weight: 600;
  color: var(--muted);
}

.stat-value.small {
  font-size: 13px;
  font-weight: 600;
  line-height: 1.6;
}

.stat-label {
  margin-top: 4px;
  color: var(--muted);
  font-size: 11.5px;
}

.questions {
  border: 1px solid var(--soft);
  border-radius: 14px;
  background: var(--card);
  box-shadow: var(--shadow-soft);
  overflow: hidden;
}

.questions-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 14px 18px;
  border-bottom: 1px solid var(--soft);
  font-size: 13px;
  font-weight: 700;
  color: var(--ink);
}

.question {
  display: flex;
  gap: 14px;
  padding: 14px 18px;
  border-bottom: 1px solid var(--soft);
}

.question:last-child {
  border-bottom: none;
}

.question.unanswered {
  opacity: 0.62;
}

.q-index {
  flex: 0 0 26px;
  height: 26px;
  border-radius: 50%;
  background: var(--hover);
  color: var(--muted);
  font-size: 11px;
  font-weight: 700;
  display: flex;
  align-items: center;
  justify-content: center;
}

.q-body {
  flex: 1;
  min-width: 0;
}

.q-title {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.q-word {
  font-size: 15px;
  font-weight: 800;
  color: var(--ink);
}

.q-ipa {
  color: var(--muted);
  font-size: 12px;
}

.speaker {
  border: none;
  background: transparent;
  cursor: pointer;
  font-size: 13px;
  padding: 0;
}

.q-type,
.retry-tag,
.result-tag {
  padding: 1px 7px;
  border-radius: 999px;
  font-size: 10.5px;
  font-weight: 700;
}

.q-type {
  background: var(--hover);
  color: var(--muted);
}

.retry-tag {
  background: var(--accent-soft);
  color: var(--accent);
}

.result-tag.ok {
  background: rgba(46, 160, 67, 0.12);
  color: #2ea043;
}

.result-tag.bad {
  background: rgba(211, 51, 51, 0.12);
  color: #d33;
}

.result-tag.skip {
  background: var(--hover);
  color: var(--muted);
}

.q-cn {
  margin-top: 5px;
  color: var(--zh);
  font-size: 12.5px;
}

.q-answers {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 16px;
  margin-top: 7px;
  color: var(--muted);
  font-size: 12px;
}

.q-time {
  color: var(--muted);
  opacity: 0.8;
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

@media (max-width: 720px) {
  .head {
    flex-direction: column;
    align-items: flex-start;
  }

  .summary {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .stat.wide {
    grid-column: span 2;
  }

  .question {
    padding: 12px 14px;
  }
}
</style>
