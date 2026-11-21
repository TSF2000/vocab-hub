<template>
  <div class="page">
    <header class="brand">
      <div class="kicker">PRACTICE · TRANSLATION</div>
      <h1>翻译练习</h1>
      <div class="muted">选好模式与题量，点击开始 · 错题将进入错题本，并在本轮分散重练 3 次（不计分）</div>
    </header>

    <!-- 练习中心 -->
    <section v-if="!started" class="panel">
      <div v-if="activeSession" class="resume-banner">
        <div class="resume-copy">
          <div class="resume-title">上次练习未完成</div>
          <div class="resume-meta">{{ resumeMeta }}</div>
        </div>
        <div class="resume-actions">
          <button class="btn primary" @click="resumeActive">
            继续上次练习（{{ resumeLabel }}）
          </button>
          <button class="btn" @click="discardActive">放弃进度</button>
        </div>
      </div>

      <div class="field">
        <div class="field-label">选择模式</div>
        <div class="mode-grid">
          <button
            v-for="m in MODES"
            :key="m.key"
            class="mode-card"
            :class="{ active: mode === m.key }"
            @click="mode = m.key"
          >
            <span class="mode-glyph">{{ m.glyph }}</span>
            <span class="mode-title">{{ m.name }}</span>
            <span class="mode-desc">{{ m.desc }}</span>
          </button>
        </div>
      </div>

      <div class="field">
        <div class="field-label">题量</div>
        <div class="chips" :class="{ muted: onlyWrong }">
          <button
            v-for="c in COUNTS"
            :key="c.value"
            class="chip"
            :class="{ active: !onlyWrong && count === c.value }"
            :disabled="onlyWrong"
            @click="count = c.value"
          >{{ c.label }}</button>
        </div>
      </div>

      <div v-if="sourceOptions.length" class="field">
        <div class="field-label">词表范围</div>
        <el-select
          :model-value="selectedSources"
          class="filter-select wide"
          multiple
          collapse-tags
          collapse-tags-tooltip
          clearable
          placeholder="全部文件"
          @update:model-value="onSourcesChange"
        >
          <el-option
            v-for="opt in sourceOptions"
            :key="opt.source"
            :label="`${sourceLabel(opt.source)}（${opt.count}）`"
            :value="opt.source"
          />
        </el-select>
        <div class="range-note">不选则从全部文件中出题 · 与单词学习页的筛选联动</div>
      </div>

      <div class="field">
        <div class="field-label">练习范围</div>
        <div class="chips">
          <button
            class="chip toggle"
            :class="{ active: excludeFamiliar }"
            @click="excludeFamiliar = !excludeFamiliar"
          >
            <span class="tick">{{ excludeFamiliar ? '✓' : '+' }}</span>
            过滤熟词 ({{ familiarCount }})
          </button>
          <button
            class="chip toggle"
            :class="{ active: onlyWrong }"
            @click="onlyWrong = !onlyWrong"
          >
            <span class="tick">{{ onlyWrong ? '✓' : '+' }}</span>
            只做错题 ({{ wrongCount }})
          </button>
        </div>
        <div class="range-note">
          两个开关可叠加 · 默认过滤熟词，可手动关闭 · 开启「只做错题」时练完全部错题
        </div>
      </div>

      <div class="field">
        <div class="field-label">答题节奏</div>
        <div class="chips">
          <button
            class="chip toggle"
            :class="{ active: autoNext }"
            @click="toggleAutoNext"
          >
            <span class="tick">{{ autoNext ? '✓' : '+' }}</span>
            答对自动下一题
          </button>
        </div>
        <div class="range-note">答对后约 0.6 秒进入下一题；答错会停留在反馈页</div>
      </div>

      <div class="actions">
        <button class="btn primary" :disabled="loading" @click="startQuiz">
          {{ loading ? '生成中…' : '开始练习' }}
        </button>
      </div>
    </section>

    <!-- 答题区 -->
    <section v-else-if="currentIdx < questions.length" class="panel quiz-panel">
      <div class="quiz-head">
        <span v-if="current.retry" class="quiz-index retry-index">
          错题重练 · 第 {{ current.retryNo }} / 3 次
        </span>
        <span v-else class="quiz-index">第 {{ originalQuestionNumber }} / {{ originalTotal }} 题</span>
        <div class="progress">
          <i :style="{ width: `${progressPercent}%` }"></i>
        </div>
      </div>

      <div class="stem">
        <div class="stem-text">{{ current.stem }}</div>
        <div v-if="current.type === 'en2zh' || answered" class="stem-sub">
          <span>{{ current.ipa }}</span>
          <button class="speaker" @click="playCurrent">🔊</button>
        </div>
      </div>

      <div class="options">
        <button
          v-for="(opt, i) in current.options"
          :key="i"
          class="option"
          :class="optionClass(i)"
          :disabled="answered"
          @click="choose(i)"
        >
          <span class="option-badge">{{ 'ABCD'[i] }}</span>
          <span class="option-text">{{ opt }}</span>
        </button>
      </div>

      <div v-if="answered" class="feedback">
        <div class="feedback-row">
          <span class="feedback-label">答案</span>
          <span class="feedback-value">{{ current.word }} — {{ current.cn }}</span>
        </div>
        <div v-if="current.example" class="feedback-row">
          <span class="feedback-label">例句</span>
          <span class="feedback-value example-value">
            <span>{{ current.example }}</span>
            <button class="speaker example-speaker" title="朗读例句" @click="playExample">🔊</button>
          </span>
        </div>
        <div v-if="current.example_zh" class="feedback-row">
          <span class="feedback-label">翻译</span>
          <span class="feedback-value example-zh">{{ current.example_zh }}</span>
        </div>
        <div class="feedback-actions">
          <button
            class="familiar-toggle"
            :class="{ on: rootsOpen }"
            :aria-expanded="rootsOpen"
            @click.stop="rootsOpen = !rootsOpen"
          >{{ rootsOpen ? '收起词根' : '词根' }}</button>
          <button
            class="familiar-toggle"
            :class="{ on: isCurrentFamiliar }"
            :title="isCurrentFamiliar ? '点击取消标熟' : '加入熟词本，下次练习不再出现'"
            @click="toggleFamiliar"
          >{{ isCurrentFamiliar ? '✓ 已熟' : '标熟' }}</button>
          <button class="btn primary" :disabled="submitting" @click="next">下一题</button>
          <span class="key-hint">Enter 下一题</span>
        </div>
        <div v-if="rootsOpen" class="roots-block" @click.stop>
          <WordRootsCard v-bind="rootsProps(current)" />
        </div>
      </div>
    </section>

    <!-- 结果页 -->
    <section v-else class="panel result-panel">
      <div class="kicker">RESULT</div>
      <div class="score">{{ resultSummary?.correct_count ?? correctCount }}<span>/ {{ resultSummary?.question_count ?? originalTotal }}</span></div>
      <div class="score-label">正确率 {{ resultAccuracy }}%</div>
      <div v-if="resultSummary?.duration_seconds !== undefined" class="score-label">
        用时 {{ formatDuration(resultSummary.duration_seconds) }}
      </div>
      <div v-if="resultSummary?.wrong_count" class="score-wrong">错题 {{ resultSummary.wrong_count }} 题，已记入错题本</div>
      <div v-if="resultSummary?.wrong_count" class="score-retry">本轮错题已完成 3 次重练（重练不计分）</div>
      <div v-if="resultWrongWords.length" class="result-wrong">
        <div class="rw-title">本次错词（{{ resultWrongWords.length }}）</div>
        <div class="rw-list">
          <span v-for="item in resultWrongWords" :key="item.word_id" class="rw-item">{{ item.word }}</span>
        </div>
        <button class="btn" :disabled="replaying" @click="replayWrongWords">
          {{ replaying ? '准备中…' : '只用这些错词再练一轮' }}
        </button>
      </div>
      <div class="actions center">
        <button v-if="resultSummary?.id" class="btn" @click="viewDetail">查看本次详情</button>
        <button class="btn primary" @click="backToConfig">返回练习中心</button>
      </div>
    </section>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onBeforeUnmount } from 'vue'
import { useRouter } from 'vue-router'
import {
  getWordAudio,
  getExampleAudio,
  getMarkCounts,
  getMarks,
  addMark,
  removeMark,
  importWrongMarks,
  startPracticeSession,
  getActivePracticeSession,
  getPracticeSession,
  submitPracticeAnswer,
  advancePracticeSession,
  abandonPracticeSession
} from '../api'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  sourceOptions,
  selectedSources,
  sourceLabel,
  saveSelectedSources,
  loadSourceOptions
} from '../composables/sourceFilter'
import WordRootsCard from '../components/WordRootsCard.vue'

const router = useRouter()

const MODES = [
  { key: 'mix', glyph: '⇄', name: '混合', desc: '英→中 / 中→英 随机' },
  { key: 'en2zh', glyph: 'A', name: '英→中', desc: '看单词选中文释义' },
  { key: 'zh2en', glyph: '中', name: '中→英', desc: '看中文选对应单词' }
]

const COUNTS = [
  { value: 10, label: '10 题' },
  { value: 20, label: '20 题' },
  { value: 40, label: '40 题' },
  { value: 0, label: '全部' }
]

const mode = ref('mix')
const count = ref(20)
const loading = ref(false)
const submitting = ref(false)
const excludeFamiliar = ref(true)
const onlyWrong = ref(false)
const familiarCount = ref(0)
const wrongCount = ref(0)

const questions = ref([])
const currentIdx = ref(0)
const selectedIdx = ref(-1)
const answered = ref(false)
const correctCount = ref(0)
const started = ref(false)
const familiarIds = ref(new Set())
const activeSession = ref(null)
const activePayload = ref(null)
const resultSummary = ref(null)
const resultWrongWords = ref([])
const replaying = ref(false)
const autoNext = ref(localStorage.getItem('vocab:auto-next') === 'true')
const rootsOpen = ref(true)
const sessionId = ref(null)
const sessionQuestionCount = ref(0)

let questionShownAt = Date.now()
let autoNextTimer = null

const STORAGE_KEY = 'vocab-hub-wrong'

const current = computed(() => questions.value[currentIdx.value] || {})

const originalTotal = computed(() => (
  sessionQuestionCount.value || questions.value.filter(question => !question.retry).length
))

const originalQuestionNumber = computed(() => (
  questions.value
    .slice(0, currentIdx.value + 1)
    .filter(question => !question.retry).length
))

const answeredOriginalCount = computed(() => {
  const end = Math.min(
    currentIdx.value + (answered.value ? 1 : 0),
    questions.value.length
  )
  return questions.value.slice(0, end).filter(question => !question.retry).length
})

const progressPercent = computed(() => (
  originalTotal.value ? (answeredOriginalCount.value / originalTotal.value) * 100 : 0
))

const resumeLabel = computed(() => {
  const payload = activePayload.value
  if (!payload?.session) return ''
  const idx = payload.current_position ?? 0
  const question = payload.questions?.[idx]
  if (question?.kind === 'retry') return `错题重练 · 第 ${question.retry_no} / 3 次`
  const number = (payload.questions || [])
    .slice(0, idx + 1)
    .filter(item => item.kind !== 'retry').length
  return `第 ${number} / ${payload.session.question_count} 题`
})

const resumeMeta = computed(() => {
  const session = activeSession.value
  if (!session) return ''
  return `已答 ${session.answered_count} 题 · 答对 ${session.correct_count} 题 · 用时 ${formatDuration(session.duration_seconds)}`
})

const resultAccuracy = computed(() => {
  const summary = resultSummary.value
  if (!summary || !summary.answered_count) return 0
  return Math.round((summary.correct_count / summary.answered_count) * 100)
})

const formatDuration = (seconds) => {
  const total = Number(seconds) || 0
  const minutes = Math.floor(total / 60)
  const rest = total % 60
  if (minutes <= 0) return `${rest} 秒`
  return `${minutes} 分 ${String(rest).padStart(2, '0')} 秒`
}

const errorText = (error, fallback) => {
  const detail = error?.response?.data?.detail
  if (typeof detail === 'string') return detail
  if (detail?.message) return detail.message
  return fallback
}

const wordIdOf = (question) => {
  const fromPayload = Number(question.word_id)
  if (Number.isFinite(fromPayload) && fromPayload > 0) return fromPayload
  return Number(String(question.id || '').split('-').pop())
}

const normalizeQuestion = (question) => ({
  ...question,
  word_id: wordIdOf(question),
  retry: question.kind === 'retry',
  retryNo: question.retry_no || 0,
  originId: question.origin_id || question.id
})

const splitKin = (question) => {
  const fromData = question.roots_data?.kin
  if (Array.isArray(fromData) && fromData.length) return fromData
  return (question.kin || '')
    .split(/[,，;；]/)
    .map(item => item.trim())
    .filter(Boolean)
}

const rootsProps = (question) => ({
  parts: question.roots_data?.parts || [],
  explanation: question.roots_data?.explanation || '',
  kin: splitKin(question),
  rawRoots: question.roots || ''
})

const isCurrentFamiliar = computed(() => familiarIds.value.has(wordIdOf(current.value)))

const loadCounts = async () => {
  try {
    const { data } = await getMarkCounts()
    familiarCount.value = data.familiar
    wrongCount.value = data.wrong
  } catch {
    /* 游客或网络异常时忽略 */
  }
}

const loadFamiliarIds = async () => {
  try {
    const { data } = await getMarks('familiar')
    familiarIds.value = new Set(data.map(item => item.word_id))
  } catch {
    /* ignore */
  }
}

const onSourcesChange = (list) => {
  saveSelectedSources(list)
}

const migrateLocalWrong = async () => {
  let saved = null
  try {
    saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || 'null')
  } catch {
    saved = null
  }
  if (!Array.isArray(saved) || !saved.length) {
    try {
      localStorage.removeItem(STORAGE_KEY)
    } catch {
      /* ignore */
    }
    return
  }
  const ids = [...new Set(saved.map(x => Number(String(x).split('-').pop())).filter(Number.isFinite))]
  if (ids.length) {
    try {
      await importWrongMarks(ids)
      ElMessage.success(`已把 ${ids.length} 道旧错题迁移到错题本`)
    } catch {
      return
    }
  }
  try {
    localStorage.removeItem(STORAGE_KEY)
  } catch {
    /* ignore */
  }
}

const loadActiveSession = async () => {
  try {
    const { data } = await getActivePracticeSession()
    activePayload.value = data.session ? data : null
    activeSession.value = data.session || null
  } catch {
    activePayload.value = null
    activeSession.value = null
  }
}

const applyPayload = (data) => {
  clearTimeout(autoNextTimer)
  resultWrongWords.value = []
  sessionId.value = data.session.id
  sessionQuestionCount.value = data.session.question_count || 0
  activeSession.value = data.session
  questions.value = (data.questions || []).map(normalizeQuestion)
  currentIdx.value = data.current_position ?? data.session.current_position ?? 0
  const question = questions.value[currentIdx.value]
  answered.value = !!question && question.selected_idx !== null && question.selected_idx !== undefined
  selectedIdx.value = answered.value ? question.selected_idx : -1
  correctCount.value = data.session.correct_count || 0
  wrongCount.value = data.session.wrong_count || 0
  resultSummary.value = null
  started.value = true
  rootsOpen.value = true
  questionShownAt = Date.now()
  autoPlayCurrent()
}

const startQuiz = async () => {
  if (onlyWrong.value && !wrongCount.value) {
    ElMessage.info('错题本为空，先做几道练习吧')
    return
  }
  let force = false
  if (activeSession.value) {
    try {
      await ElMessageBox.confirm(
        '已有未完成的练习。开始新练习后，旧练习会保留在历史中但不能再继续。是否开始新的练习？',
        '开始新练习',
        { confirmButtonText: '开始新的', cancelButtonText: '取消', type: 'warning' }
      )
      force = true
    } catch {
      return
    }
  }
  loading.value = true
  try {
    const payload = {
      mode: mode.value,
      count: onlyWrong.value ? 0 : count.value,
      exclude_familiar: excludeFamiliar.value,
      only_wrong: onlyWrong.value,
      sources: selectedSources.value,
      force
    }
    let response
    try {
      response = await startPracticeSession(payload)
    } catch (error) {
      if (error?.response?.status === 409) {
        await ElMessageBox.confirm(
          '已有未完成的练习。开始新练习后，旧练习会保留在历史中但不能再继续。是否开始新的练习？',
          '存在未完成练习',
          { confirmButtonText: '开始新的', cancelButtonText: '取消', type: 'warning' }
        )
        response = await startPracticeSession({ ...payload, force: true })
      } else {
        throw error
      }
    }
    activePayload.value = response.data
    applyPayload(response.data)
  } catch (error) {
    if (error !== 'cancel') {
      ElMessage.error(errorText(error, '开始练习失败'))
    }
  } finally {
    loading.value = false
  }
}

const resumeActive = async () => {
  if (!activePayload.value) await loadActiveSession()
  if (!activePayload.value?.session) {
    ElMessage.info('没有可继续的练习')
    return
  }
  applyPayload(activePayload.value)
}

const discardActive = async () => {
  if (!activeSession.value) return
  try {
    await ElMessageBox.confirm('确定放弃上次未完成的练习吗？已答内容会保留在历史中。', '放弃进度', {
      confirmButtonText: '放弃',
      cancelButtonText: '取消',
      type: 'warning'
    })
  } catch {
    return
  }
  try {
    await abandonPracticeSession(activeSession.value.id)
    activeSession.value = null
    activePayload.value = null
    loadCounts()
    ElMessage.success('已放弃上次练习')
  } catch (error) {
    ElMessage.error(errorText(error, '放弃失败'))
  }
}

const insertRetries = (retries) => {
  const sorted = [...retries].sort((a, b) => a.position - b.position)
  for (const item of sorted) {
    const position = Math.max(0, Math.min(item.position, questions.value.length))
    questions.value.splice(position, 0, normalizeQuestion({
      ...item.question,
      kind: 'retry',
      retry_no: item.retry_no
    }))
  }
}

const choose = async (i) => {
  if (answered.value || submitting.value) return
  submitting.value = true
  const position = currentIdx.value
  const elapsed = Math.max(0, Math.min(600, Math.round((Date.now() - questionShownAt) / 1000)))
  try {
    const { data } = await submitPracticeAnswer(sessionId.value, {
      position,
      selected_idx: i,
      elapsed_seconds: elapsed
    })
    selectedIdx.value = i
    answered.value = true
    const question = current.value
    question.selected_idx = i
    question.is_correct = data.is_correct ? 1 : 0
    if (Array.isArray(data.inserted_retries) && data.inserted_retries.length) {
      insertRetries(data.inserted_retries)
    }
    correctCount.value = data.session.correct_count || 0
    wrongCount.value = data.session.wrong_count || 0
    if (autoNext.value && data.is_correct) scheduleAutoNext()
  } catch (error) {
    ElMessage.error(errorText(error, '提交答案失败，请重试'))
  } finally {
    submitting.value = false
  }
}

const optionClass = (i) => {
  if (!answered.value) return ''
  if (i === current.value.answer_idx) return 'is-correct'
  if (i === selectedIdx.value) return 'is-wrong'
  return 'is-dim'
}

const next = async () => {
  clearTimeout(autoNextTimer)
  if (!answered.value || submitting.value) return
  submitting.value = true
  const position = currentIdx.value
  try {
    const { data } = await advancePracticeSession(sessionId.value, { position })
    if (data.status === 'completed') {
      resultSummary.value = data.session
      activeSession.value = null
      activePayload.value = null
      currentIdx.value = questions.value.length
      answered.value = false
      selectedIdx.value = -1
      loadCounts()
      loadResultWrongWords(data.session)
    } else {
      currentIdx.value = data.current_position
      answered.value = false
      selectedIdx.value = -1
      questionShownAt = Date.now()
      autoPlayCurrent()
    }
  } catch (error) {
    ElMessage.error(errorText(error, '进入下一题失败，请重试'))
  } finally {
    submitting.value = false
  }
}

let wordAudio = null

const stopWordAudio = () => {
  if (wordAudio) {
    wordAudio.pause()
    wordAudio.currentTime = 0
  }
}

const playWordAudio = (question, { silent = false } = {}) => {
  const wordId = wordIdOf(question)
  if (!Number.isFinite(wordId)) return
  stopWordAudio()
  wordAudio = new Audio(getWordAudio(wordId))
  wordAudio.play().catch(() => {
    if (!silent) ElMessage.warning('音频加载失败')
  })
}

const playExample = () => {
  const wordId = wordIdOf(current.value)
  if (!Number.isFinite(wordId)) return
  stopWordAudio()
  wordAudio = new Audio(getExampleAudio(wordId))
  wordAudio.play().catch(() => ElMessage.warning('例句音频加载失败'))
}

const toggleFamiliar = async () => {
  const wordId = wordIdOf(current.value)
  if (!Number.isFinite(wordId)) return
  const wasFamiliar = familiarIds.value.has(wordId)
  try {
    if (wasFamiliar) {
      await removeMark('familiar', wordId)
      familiarIds.value.delete(wordId)
      familiarCount.value = Math.max(0, familiarCount.value - 1)
    } else {
      await addMark('familiar', wordId)
      familiarIds.value.add(wordId)
      familiarCount.value++
    }
    familiarIds.value = new Set(familiarIds.value)
    ElMessage.success(wasFamiliar ? '已取消标熟' : '已标熟，下次练习不再出现')
  } catch {
    ElMessage.error('操作失败')
  }
}

const autoPlayCurrent = () => {
  if (current.value.type === 'en2zh') playWordAudio(current.value, { silent: true })
}

const playCurrent = () => playWordAudio(current.value)

const viewDetail = () => {
  if (resultSummary.value?.id) router.push(`/history/${resultSummary.value.id}`)
}

const backToConfig = async () => {
  clearTimeout(autoNextTimer)
  resultWrongWords.value = []
  started.value = false
  resultSummary.value = null
  questions.value = []
  currentIdx.value = 0
  answered.value = false
  selectedIdx.value = -1
  await loadActiveSession()
  loadCounts()
  loadFamiliarIds()
}

const toggleAutoNext = () => {
  autoNext.value = !autoNext.value
  localStorage.setItem('vocab:auto-next', String(autoNext.value))
}

const scheduleAutoNext = () => {
  clearTimeout(autoNextTimer)
  autoNextTimer = setTimeout(() => {
    if (answered.value && !submitting.value) next()
  }, 600)
}

const startAssignment = async (assignmentId) => {
  loading.value = true
  try {
    const payload = { mode: mode.value, assignment_id: assignmentId, force: false }
    let response
    try {
      response = await startPracticeSession(payload)
    } catch (error) {
      if (error?.response?.status === 409) {
        await ElMessageBox.confirm(
          '已有未完成的练习。开始作业练习会结束当前练习（旧练习保留在历史中），是否继续？',
          '存在未完成练习',
          { confirmButtonText: '开始作业', cancelButtonText: '取消', type: 'warning' }
        )
        response = await startPracticeSession({ ...payload, force: true })
      } else {
        throw error
      }
    }
    activePayload.value = response.data
    applyPayload(response.data)
  } catch (error) {
    if (error !== 'cancel') {
      ElMessage.error(errorText(error, '开始作业失败'))
    }
    router.replace({ path: '/assignments' })
  } finally {
    loading.value = false
  }
}

const startDailyPlan = async (planId, force = false) => {
  loading.value = true
  try {
    const payload = { mode: 'en2zh', count: 0, daily_plan_id: planId, force }
    let response
    try {
      response = await startPracticeSession(payload)
    } catch (error) {
      if (error?.response?.status === 409) {
        await ElMessageBox.confirm(
          '已有未完成的练习。开始今日复习会结束当前练习（旧练习保留在历史中），是否继续？',
          '存在未完成练习',
          { confirmButtonText: '开始复习', cancelButtonText: '取消', type: 'warning' }
        )
        response = await startPracticeSession({ ...payload, force: true })
      } else {
        throw error
      }
    }
    activePayload.value = response.data
    applyPayload(response.data)
  } catch (error) {
    if (error !== 'cancel') {
      ElMessage.error(errorText(error, '开始今日复习失败'))
    }
  } finally {
    loading.value = false
  }
}

const startDueReview = async () => {
  loading.value = true
  try {
    const { data } = await startPracticeSession({
      mode: 'mix',
      count: 0,
      wrong_due: true
    })
    applyPayload(data)
  } catch (error) {
    if (error?.response?.status === 400) {
      ElMessage.info('今天没有到期待复习的错词')
    } else {
      ElMessage.error(errorText(error, '开始复习失败'))
    }
  } finally {
    loading.value = false
  }
}

const loadResultWrongWords = async (session) => {
  resultWrongWords.value = []
  if (!session?.id) return
  try {
    const { data } = await getPracticeSession(session.id)
    const seen = new Set()
    for (const question of data.questions || []) {
      if (
        question.kind === 'original' &&
        question.is_correct === 0 &&
        !seen.has(question.word_id)
      ) {
        seen.add(question.word_id)
        resultWrongWords.value.push({ word_id: question.word_id, word: question.word })
      }
    }
  } catch {
    /* 详情加载失败不影响结果页 */
  }
}

const replayWrongWords = async () => {
  const ids = resultWrongWords.value.map(item => item.word_id)
  if (!ids.length) return
  replaying.value = true
  try {
    const { data } = await startPracticeSession({
      mode: 'mix',
      count: 0,
      word_ids: ids
    })
    resultSummary.value = null
    applyPayload(data)
  } catch (error) {
    ElMessage.error(errorText(error, '开始复习失败'))
  } finally {
    replaying.value = false
  }
}

const onKeydown = (e) => {
  if (!started.value || currentIdx.value >= questions.value.length) return
  if (window.innerWidth <= 720) return
  if (e.isComposing || e.ctrlKey || e.altKey || e.metaKey) return
  const tag = document.activeElement?.tagName
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return

  if (e.key === 'Enter') {
    if (!answered.value) return
    e.preventDefault()
    next()
    return
  }
  if (answered.value) return

  const key = e.key.toLowerCase()
  const digit = '1234'.indexOf(key)
  const idx = digit >= 0 ? digit : 'abcd'.indexOf(key)
  if (idx < 0 || idx >= current.value.options.length) return
  e.preventDefault()
  choose(idx)
}

onMounted(async () => {
  await migrateLocalWrong()
  await loadActiveSession()
  loadSourceOptions()
  loadCounts()
  loadFamiliarIds()
  window.addEventListener('keydown', onKeydown)
  const assignmentId = Number(router.currentRoute.value.query.assignment || 0)
  if (assignmentId) {
    router.replace({ path: '/quiz' })
    if (activeSession.value && activeSession.value.assignment_id === assignmentId) {
      ElMessage.info('已恢复该作业的练习')
      resumeActive()
    } else {
      startAssignment(assignmentId)
    }
    return
  }
  if (router.currentRoute.value.query.due === '1') {
    router.replace({ path: '/quiz' })
    if (activeSession.value) {
      ElMessage.info('已恢复上次未完成的练习')
      resumeActive()
    } else {
      startDueReview()
    }
    return
  }
  const planId = Number(router.currentRoute.value.query.plan || 0)
  if (planId) {
    router.replace({ path: '/quiz' })
    if (activeSession.value) {
      try {
        await ElMessageBox.confirm(
          '你有未完成的练习。开始今日复习会结束当前练习（旧练习保留在历史中），是否继续？',
          '存在未完成练习',
          { confirmButtonText: '开始今日复习', cancelButtonText: '继续上次练习', type: 'warning' }
        )
        startDailyPlan(planId, true)
      } catch {
        resumeActive()
      }
    } else {
      startDailyPlan(planId)
    }
  }
})

onBeforeUnmount(() => {
  clearTimeout(autoNextTimer)
  window.removeEventListener('keydown', onKeydown)
  stopWordAudio()
})
</script>


<style scoped>
.page {
  max-width: 860px;
  margin: 0 auto;
  padding: 34px 18px 80px;
}

.brand {
  text-align: center;
  margin-bottom: 20px;
}

.kicker {
  font-size: 11px;
  letter-spacing: 0.22em;
  text-transform: uppercase;
  color: var(--accent);
  font-weight: 700;
}

.brand h1 {
  font-size: 27px;
  letter-spacing: -0.02em;
  margin: 8px 0 6px;
  font-weight: 800;
  color: var(--ink);
}

.brand .muted {
  font-size: 12.5px;
  color: var(--muted);
}

.panel {
  background: var(--card);
  border: 1px solid var(--soft);
  border-radius: 14px;
  padding: 24px 26px;
  box-shadow: var(--shadow);
}

.resume-banner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  margin: -4px 0 24px;
  padding: 14px 16px;
  border: 1px solid var(--accent-2);
  border-radius: 12px;
  background: var(--accent-soft);
}

.resume-title {
  color: var(--ink);
  font-size: 14px;
  font-weight: 700;
}

.resume-meta {
  margin-top: 4px;
  color: var(--muted);
  font-size: 12px;
}

.resume-actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  flex-wrap: wrap;
  gap: 8px;
}

.resume-actions .btn {
  padding: 9px 16px;
  white-space: nowrap;
}

.field {
  margin-bottom: 22px;
}

.field-label {
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 0.08em;
  color: var(--muted);
  margin-bottom: 10px;
}

.mode-grid {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 10px;
}

.mode-card {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 2px;
  padding: 14px 16px;
  border: 1px solid var(--soft);
  border-radius: 12px;
  background: transparent;
  color: var(--zh);
  cursor: pointer;
  font-family: inherit;
  text-align: left;
  transition: 0.16s;
}

.mode-card:hover {
  border-color: var(--edge);
}

.mode-card.active {
  border-color: var(--accent);
  background: var(--accent-soft);
}

.mode-glyph {
  font-size: 18px;
  font-weight: 800;
  color: var(--accent);
  line-height: 1.3;
}

.mode-title {
  font-size: 14px;
  font-weight: 700;
  color: var(--ink);
}

.mode-desc {
  font-size: 11.5px;
  color: var(--muted);
}

.chips {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}

.chip {
  border: 1px solid var(--soft);
  background: transparent;
  color: var(--zh);
  border-radius: 999px;
  padding: 7px 16px;
  font-size: 12.5px;
  font-weight: 600;
  font-family: inherit;
  cursor: pointer;
  transition: 0.16s;
}

.chip:hover {
  border-color: var(--edge);
}

.chip.active {
  background: var(--accent);
  border-color: var(--accent);
  color: #fff;
}

.chip:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.chips.muted .chip:not(:disabled) {
  opacity: 1;
}

.chip.toggle {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.chip.toggle .tick {
  font-size: 11px;
  opacity: 0.75;
}

.chip.toggle.active .tick {
  opacity: 1;
}

.range-note {
  margin-top: 9px;
  font-size: 11.5px;
  color: var(--muted);
  line-height: 1.7;
}

.actions {
  display: flex;
  gap: 10px;
  margin-top: 26px;
}

.actions.center {
  justify-content: center;
  margin-top: 20px;
}

.btn {
  border-radius: 999px;
  border: 1px solid var(--soft);
  background: transparent;
  color: var(--accent-2);
  font-family: inherit;
  font-size: 13px;
  font-weight: 700;
  padding: 11px 26px;
  cursor: pointer;
  transition: 0.16s;
}

.btn:hover {
  border-color: var(--edge);
}

.btn.primary {
  background: var(--accent);
  border-color: var(--accent);
  color: #fff;
  padding: 11px 30px;
}

.btn.primary:hover {
  opacity: 0.92;
}

.btn:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

.quiz-panel {
  padding: 22px 24px 24px;
}

.quiz-head {
  display: flex;
  align-items: center;
  gap: 14px;
  margin-bottom: 22px;
}

.quiz-index {
  font-size: 12.5px;
  color: var(--muted);
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}

.retry-index {
  color: var(--accent);
  font-weight: 700;
}

.progress {
  flex: 1;
  height: 4px;
  border-radius: 999px;
  background: var(--soft);
  overflow: hidden;
}

.progress i {
  display: block;
  height: 100%;
  background: var(--accent);
  border-radius: 999px;
  transition: width 0.25s ease;
}

.stem {
  text-align: center;
  padding: 14px 0 26px;
}

.stem-text {
  font-size: 30px;
  font-weight: 800;
  letter-spacing: -0.01em;
  color: var(--ink);
  word-break: break-word;
}

.stem-sub {
  margin-top: 8px;
  font-family: Cambria, 'Times New Roman', serif;
  font-size: 14px;
  color: var(--accent-2);
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 4px;
}

.speaker {
  border: none;
  background: transparent;
  cursor: pointer;
  font-size: 13px;
  opacity: 0.7;
}

.speaker:hover {
  opacity: 1;
}

.options {
  display: flex;
  flex-direction: column;
  gap: 9px;
}

.option {
  display: flex;
  align-items: center;
  gap: 12px;
  width: 100%;
  padding: 12px 15px;
  border: 1px solid var(--soft);
  border-radius: 12px;
  background: transparent;
  color: var(--zh);
  font-family: inherit;
  font-size: 13.5px;
  text-align: left;
  cursor: pointer;
  transition: 0.14s;
}

.option:hover:not(:disabled) {
  border-color: var(--accent);
  background: var(--accent-soft);
}

.option:disabled {
  cursor: default;
}

.option-badge {
  flex: 0 0 24px;
  height: 24px;
  border-radius: 50%;
  border: 1px solid var(--soft);
  color: var(--muted);
  font-size: 11px;
  font-weight: 700;
  display: flex;
  align-items: center;
  justify-content: center;
}

.option.is-correct {
  border-color: #3fa46a;
  background: rgba(63, 164, 106, 0.13);
  color: var(--ink);
}

.option.is-correct .option-badge {
  border-color: #3fa46a;
  background: #3fa46a;
  color: #fff;
}

.option.is-wrong {
  border-color: #dd5d5d;
  background: rgba(221, 93, 93, 0.12);
  color: var(--ink);
}

.option.is-wrong .option-badge {
  border-color: #dd5d5d;
  background: #dd5d5d;
  color: #fff;
}

.option.is-dim {
  opacity: 0.55;
}

.feedback {
  margin-top: 18px;
  padding-top: 16px;
  border-top: 1px dashed var(--soft);
}

.feedback-row {
  display: flex;
  gap: 12px;
  font-size: 13px;
  line-height: 1.7;
  margin-bottom: 6px;
}

.feedback-label {
  flex: 0 0 34px;
  color: var(--muted);
  font-size: 12px;
  padding-top: 1px;
}

.feedback-value {
  color: var(--zh);
}

.feedback-actions {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-top: 14px;
  flex-wrap: wrap;
}

.roots-block {
  margin-top: 4px;
}

.feedback-actions .btn {
  margin-top: 0;
}

.key-hint {
  font-size: 11.5px;
  color: var(--muted);
}

.familiar-toggle {
  border: 1px solid var(--soft);
  background: transparent;
  color: var(--accent-2);
  border-radius: 999px;
  padding: 9px 18px;
  font-size: 12.5px;
  font-weight: 600;
  font-family: inherit;
  cursor: pointer;
  transition: 0.16s;
}

.familiar-toggle:hover {
  border-color: var(--accent);
  color: var(--accent);
}

.familiar-toggle.on {
  background: var(--accent-soft);
  border-color: var(--accent-2);
  color: var(--accent-2);
  font-weight: 700;
}

.example-value {
  display: inline-flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 4px;
}

.example-speaker {
  font-size: 12px;
  line-height: 1;
  opacity: 0.75;
}

.example-speaker:hover {
  opacity: 1;
}

.example-zh {
  color: var(--muted);
}

.result-panel {
  text-align: center;
  padding: 34px 24px;
}

.score {
  font-size: 56px;
  font-weight: 800;
  color: var(--accent);
  line-height: 1.15;
  margin-top: 8px;
  font-variant-numeric: tabular-nums;
}

.score span {
  font-size: 20px;
  color: var(--muted);
  font-weight: 600;
  margin-left: 4px;
}

.score-label {
  font-size: 14px;
  font-weight: 700;
  color: var(--ink);
}

.score-wrong {
  margin-top: 6px;
  font-size: 12.5px;
  color: var(--muted);
}

.score-retry {
  margin-top: 4px;
  font-size: 12px;
  color: var(--muted);
}

.result-wrong {
  margin: 18px auto 0;
  max-width: 520px;
  text-align: left;
}

.rw-title {
  font-size: 12.5px;
  font-weight: 700;
  color: var(--ink);
  margin-bottom: 8px;
}

.rw-list {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 12px;
}

.rw-item {
  padding: 4px 10px;
  border-radius: 999px;
  background: var(--accent-soft);
  color: var(--accent-2);
  font-size: 12px;
  font-weight: 600;
}

.result-wrong .btn {
  width: 100%;
}

@media (max-width: 640px) {
  .key-hint {
    display: none;
  }
}

@media (max-width: 640px) {
  .page {
    padding: 22px 12px 56px;
  }

  .brand h1 {
    font-size: 25px;
  }

  .mode-grid {
    grid-template-columns: 1fr;
  }

  .stem-text {
    font-size: 24px;
  }

  .panel {
    padding: 18px 16px;
  }

  .resume-banner {
    align-items: flex-start;
    flex-direction: column;
  }

  .resume-actions {
    width: 100%;
    justify-content: flex-start;
  }

  .resume-actions .btn {
    white-space: normal;
  }

  .actions .btn {
    width: 100%;
  }
}
</style>
