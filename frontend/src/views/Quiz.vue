<template>
  <div class="page">
    <header class="brand">
      <div class="kicker">PRACTICE · TRANSLATION</div>
      <h1>翻译练习</h1>
      <div class="muted">选好模式与题量，点击开始 · 错题将进入错题本，并在本轮分散重练 3 次（不计分）</div>
    </header>

    <!-- 练习中心 -->
    <section v-if="!started" class="panel">
      <div v-if="savedSession" class="resume-banner">
        <div class="resume-copy">
          <div class="resume-title">上次练习未完成</div>
          <div class="resume-meta">已答对 {{ savedSession.correctCount }} 题，可从当前进度继续</div>
        </div>
        <div class="resume-actions">
          <button class="btn primary" @click="resumeSavedQuiz">
            继续上次练习（{{ resumeLabel }}）
          </button>
          <button class="btn" @click="discardSavedQuiz">放弃进度</button>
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
          <button class="btn primary" @click="next">下一题</button>
        </div>
        <div v-if="rootsOpen" class="roots-block" @click.stop>
          <WordRootsCard v-bind="rootsProps(current)" />
        </div>
      </div>
    </section>

    <!-- 结果页 -->
    <section v-else class="panel result-panel">
      <div class="kicker">RESULT</div>
      <div class="score">{{ correctCount }}<span>/ {{ originalTotal }}</span></div>
      <div class="score-label">正确率 {{ Math.round(correctCount / originalTotal * 100) }}%</div>
      <div v-if="wrongList.length" class="score-wrong">错题 {{ wrongList.length }} 题，已记入错题本</div>
      <div v-if="wrongList.length" class="score-retry">本轮错题已完成 3 次重练（重练不计分）</div>
      <div class="actions center">
        <button class="btn primary" @click="backToConfig">返回练习中心</button>
      </div>
    </section>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onBeforeUnmount } from 'vue'
import {
  generateQuiz,
  getWordAudio,
  getExampleAudio,
  getMarkCounts,
  getMarks,
  addMark,
  removeMark,
  importWrongMarks
} from '../api'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  sourceOptions,
  selectedSources,
  sourceLabel,
  saveSelectedSources,
  loadSourceOptions
} from '../composables/sourceFilter'
import { readQuizSession, writeQuizSession, clearQuizSession } from '../composables/quizSession'
import WordRootsCard from '../components/WordRootsCard.vue'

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
const excludeFamiliar = ref(true)
const onlyWrong = ref(false)
const familiarCount = ref(0)
const wrongCount = ref(0)

const questions = ref([])
const currentIdx = ref(0)
const selectedIdx = ref(-1)
const answered = ref(false)
const correctCount = ref(0)
const wrongList = ref([])
const started = ref(false)
const familiarIds = ref(new Set())
const savedSession = ref(null)
const rootsOpen = ref(false)
let storageWarningShown = false

const STORAGE_KEY = 'vocab-hub-wrong'

const current = computed(() => questions.value[currentIdx.value] || {})

const originalTotal = computed(() => questions.value.filter(question => !question.retry).length)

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
  const session = savedSession.value
  if (!session) return ''
  const question = session.questions[session.currentIdx]
  if (question?.retry) return `错题重练 · 第 ${question.retryNo} / 3 次`
  const number = session.questions
    .slice(0, session.currentIdx + 1)
    .filter(item => !item.retry).length
  const total = session.questions.filter(item => !item.retry).length
  return `第 ${number} / ${total} 题`
})

const wordIdOf = (question) => Number(String(question.id || '').split('-').pop())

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
    /* ignore */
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

// Migrate the old localStorage wrong list into the database once.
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
      return // keep localStorage and retry next time
    }
  }
  try {
    localStorage.removeItem(STORAGE_KEY)
  } catch {
    /* ignore */
  }
}

const startQuiz = async () => {
  if (onlyWrong.value && !wrongCount.value) {
    ElMessage.info('错题本为空，先做几道练习吧')
    return
  }
  if (savedSession.value) {
    try {
      await ElMessageBox.confirm('开始新练习将覆盖上次进度，是否继续？', '开始新练习', {
        confirmButtonText: '开始新练习',
        cancelButtonText: '取消',
        type: 'warning'
      })
    } catch {
      return
    }
  }
  loading.value = true
  try {
    const { data } = await generateQuiz({
      mode: mode.value,
      count: onlyWrong.value ? 0 : count.value,
      exclude_familiar: excludeFamiliar.value,
      only_wrong: onlyWrong.value,
      sources: selectedSources.value
    })
    if (!data.length) {
      if (selectedSources.value.length) ElMessage.warning('所选文件中没有可用题目')
      else if (onlyWrong.value) ElMessage.warning('错题本中没有符合范围的单词')
      else if (excludeFamiliar.value) ElMessage.warning('过滤熟词后没有可用单词')
      else ElMessage.warning('没有可用题目')
      return
    }
    beginWith(data)
  } catch {
    ElMessage.error('生成题目失败')
  } finally {
    loading.value = false
  }
}

const beginWith = (list) => {
  questions.value = list.map(question => ({
    ...question,
    retry: false,
    retryNo: 0,
    originId: question.id
  }))
  currentIdx.value = 0
  correctCount.value = 0
  wrongList.value = []
  selectedIdx.value = -1
  answered.value = false
  rootsOpen.value = false
  started.value = true
  storageWarningShown = false
  persistProgress()
  autoPlayCurrent()
}

const persistProgress = () => {
  if (!started.value || !questions.value.length || currentIdx.value >= questions.value.length) return
  const snapshot = {
    version: 1,
    questions: questions.value,
    currentIdx: currentIdx.value,
    selectedIdx: selectedIdx.value,
    answered: answered.value,
    correctCount: correctCount.value,
    wrongQuestionIds: wrongList.value.map(question => question.id),
    mode: mode.value,
    count: count.value,
    excludeFamiliar: excludeFamiliar.value,
    onlyWrong: onlyWrong.value,
    sources: [...selectedSources.value]
  }
  if (writeQuizSession(snapshot)) {
    savedSession.value = snapshot
  } else if (!storageWarningShown) {
    ElMessage.warning('进度保存失败，本次练习仍可继续')
    storageWarningShown = true
  }
}

const loadSavedProgress = () => {
  const { status, session } = readQuizSession()
  if (status === 'valid') {
    savedSession.value = session
  } else if (status === 'invalid') {
    savedSession.value = null
    ElMessage.warning('上次练习进度无法恢复，已清除')
  } else if (status === 'unavailable') {
    savedSession.value = null
    ElMessage.warning('浏览器存储不可用，本次练习将无法保存进度')
  } else {
    savedSession.value = null
  }
}

const resumeSavedQuiz = () => {
  const session = savedSession.value
  if (!session) return
  mode.value = session.mode
  count.value = session.count
  excludeFamiliar.value = session.excludeFamiliar
  onlyWrong.value = session.onlyWrong
  saveSelectedSources(session.sources)
  questions.value = session.questions
  currentIdx.value = session.currentIdx
  selectedIdx.value = session.selectedIdx
  answered.value = session.answered
  correctCount.value = session.correctCount
  rootsOpen.value = false
  const questionById = new Map(
    session.questions.filter(question => !question.retry).map(question => [question.id, question])
  )
  wrongList.value = session.wrongQuestionIds.map(id => questionById.get(id)).filter(Boolean)
  started.value = true
  storageWarningShown = false
}

const discardSavedQuiz = () => {
  if (!clearQuizSession()) {
    ElMessage.error('进度清除失败，请检查浏览器存储设置')
    return
  }
  savedSession.value = null
  ElMessage.success('已放弃上次练习进度')
}

const recordWrongAnswer = async (question) => {
  const wordId = wordIdOf(question)
  if (!Number.isFinite(wordId)) return
  try {
    await addMark('wrong', wordId)
    loadCounts()
  } catch {
    /* ignore network hiccup */
  }
}

const createRetryQuestion = (question, retryNo) => {
  const correctOption = question.options[question.answer_idx]
  const options = [...question.options]
  for (let i = options.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1))
    ;[options[i], options[j]] = [options[j], options[i]]
  }
  if (options.length > 1 && options.every((option, i) => option === question.options[i])) {
    options.push(options.shift())
  }
  return {
    ...question,
    options,
    answer_idx: options.indexOf(correctOption),
    retry: true,
    retryNo,
    originId: question.originId || question.id
  }
}

const scheduleRetries = (question) => {
  let previousIndex = currentIdx.value
  for (let retryNo = 1; retryNo <= 3; retryNo++) {
    const gap = 3 + Math.floor(Math.random() * 3)
    const insertAt = Math.min(previousIndex + gap, questions.value.length)
    questions.value.splice(insertAt, 0, createRetryQuestion(question, retryNo))
    previousIndex = insertAt
  }
}

const choose = (i) => {
  if (answered.value) return
  selectedIdx.value = i
  answered.value = true
  const question = current.value
  const correct = i === question.answer_idx
  if (!question.retry) {
    if (correct) {
      correctCount.value++
    } else {
      wrongList.value.push(question)
      recordWrongAnswer(question)
      scheduleRetries(question)
    }
  }
  persistProgress()
}

const optionClass = (i) => {
  if (!answered.value) return ''
  if (i === current.value.answer_idx) return 'is-correct'
  if (i === selectedIdx.value) return 'is-wrong'
  return 'is-dim'
}

const next = () => {
  currentIdx.value++
  selectedIdx.value = -1
  answered.value = false
  rootsOpen.value = false
  if (currentIdx.value >= questions.value.length) {
    savedSession.value = null
    if (!clearQuizSession()) ElMessage.warning('进度清除失败，返回练习中心后可重试')
  } else {
    persistProgress()
  }
  autoPlayCurrent()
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
    // 自动发音可能被浏览器自动播放策略拦截，静默失败即可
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

// 英译中题（含混合模式中的英译中题）进入时自动读一遍单词
const autoPlayCurrent = () => {
  if (current.value.type === 'en2zh') playWordAudio(current.value, { silent: true })
}

const playCurrent = () => playWordAudio(current.value)

const backToConfig = () => {
  started.value = false
  loadSavedProgress()
  loadCounts()
  loadFamiliarIds()
}

// PC only: 1-4 / A-D to choose, Enter for the next question.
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
  loadSavedProgress()
  loadSourceOptions()
  loadCounts()
  loadFamiliarIds()
  window.addEventListener('keydown', onKeydown)
})

onBeforeUnmount(() => {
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
