<template>
  <div class="page">
    <header class="brand">
      <div class="kicker">OFFLINE DICTIONARY · {{ statsLabel }}</div>
      <h1>本地词典</h1>
      <div class="muted">离线收录 {{ statsLabel }} 词条 · 英文单词与中文释义都能查</div>
    </header>

    <div ref="searchArea" class="search-area">
      <div class="search-wrap">
        <input
          ref="inputRef"
          v-model="keyword"
          class="search"
          type="search"
          :placeholder="narrow ? '查单词或中文释义…' : '查单词或中文释义…（按 / 聚焦）'"
          autocomplete="off"
          spellcheck="false"
          @input="onInput"
          @focus="onFocus"
          @click="onFocus"
          @keydown.down.prevent="moveSuggestion(1)"
          @keydown.up.prevent="moveSuggestion(-1)"
          @keydown.enter.prevent="onEnter"
          @keydown.esc="closeSuggestions"
        />
        <button v-if="keyword" class="search-clear" title="清空" @click="reset">✕</button>
      </div>

      <ul v-if="showSuggest && suggestions.length" class="suggest">
        <li
          v-for="(item, index) in suggestions"
          :key="item.word"
          :class="{ active: index === activeIndex }"
          @mousedown.prevent="choose(item.word)"
          @mouseenter="activeIndex = index"
        >
          <span class="s-word">{{ item.word }}</span>
          <span class="s-ipa">{{ item.ipa }}</span>
          <span class="s-cn">{{ item.cn }}</span>
        </li>
      </ul>
    </div>

    <div class="quick">
      <span class="quick-label">查词历史</span>
      <template v-if="history.length">
        <button
          v-for="item in history"
          :key="item"
          class="chip"
          @click="choose(item)"
        >{{ item }}</button>
        <button class="chip clear" @click="clearHistory">清空</button>
      </template>
      <span v-else class="quick-empty">还没有查过词，试试 apple 或「苹果」</span>
    </div>

    <div v-if="loading" class="state">查询中…</div>

    <template v-else-if="entry">
      <article class="entry">
        <button
          v-if="listQuery"
          class="back-link"
          @click="backToList"
        >← 返回「{{ listQuery }}」的搜索结果</button>

        <div class="entry-head">
          <div class="entry-title">
            <h2>{{ entry.word }}</h2>
            <button
              class="play-btn"
              :title="`朗读 ${entry.word}`"
              :aria-label="`朗读 ${entry.word}`"
              @click="play(entry.word)"
            >{{ playingWord === entry.word ? '❚❚' : '▶' }}</button>
          </div>
          <div class="entry-ipa">
            {{ entry.ipa || '暂无音标' }}
            <span v-if="entry.matched_form" class="form-tip">
              由 {{ entry.matched_form }} 还原
            </span>
          </div>
        </div>

        <div class="tag-row">
          <span v-for="tag in entry.tags" :key="tag" class="tag">
            {{ TAG_LABELS[tag] || tag.toUpperCase() }}
          </span>
          <span v-if="entry.collins" class="tag plain">柯林斯 {{ stars(entry.collins) }}</span>
          <span v-if="entry.oxford" class="tag plain">牛津 3000</span>
        </div>

        <div class="meaning">
          <div class="meaning-block">
            <div class="label">中文释义</div>
            <div class="cn-text">
              <span v-for="p in entry.pos" :key="p" class="pos">{{ p }}</span>
              <span class="cn-body">{{ entry.cn || '暂无中文释义' }}</span>
            </div>
          </div>

          <div v-if="entry.definition" class="meaning-block">
            <div class="label">英文释义</div>
            <div class="en-text">{{ entry.definition }}</div>
          </div>
        </div>

        <div class="entry-meta">
          <span v-if="entry.frq_rank">当代词频 #{{ entry.frq_rank }}</span>
          <span v-if="entry.bnc_rank">BNC #{{ entry.bnc_rank }}</span>
          <span>来源 · {{ entry.source === 'ecdict' ? 'ECDICT 离线词典' : entry.source }}</span>
          <span v-if="entry.ipa_source === 'cmudict'">音标 · CMUdict</span>
        </div>

        <div v-if="related.length" class="related">
          <span class="label">相关词</span>
          <button
            v-for="item in related"
            :key="item.word"
            class="chip"
            @click="choose(item.word)"
          >{{ item.word }}</button>
        </div>
      </article>
    </template>

    <template v-else-if="results.length">
      <div class="results-head">
        <span>「{{ query }}」共 <b>{{ total }}</b> 条</span>
        <span class="page-tip">第 {{ page }} / {{ totalPages }} 页</span>
      </div>

      <div class="results">
        <article
          v-for="item in results"
          :key="item.id"
          class="result-row"
          @click="openEntry(item)"
        >
          <div class="r-top">
            <span class="r-word">{{ item.word }}</span>
            <span v-if="item.ipa" class="r-ipa">{{ item.ipa }}</span>
            <span v-for="p in item.pos" :key="p" class="pos">{{ p }}</span>
          </div>
          <div class="r-cn">{{ item.cn }}</div>
        </article>
      </div>

      <div v-if="page < totalPages" class="more-wrap">
        <button class="btn ghost" :disabled="loadingMore" @click="loadMore">
          {{ loadingMore ? '加载中…' : '加载更多' }}
        </button>
      </div>
    </template>

    <div v-else-if="searched" class="state">
      <p>没有找到「{{ query }}」</p>
      <p v-if="related.length" class="state-sub">
        是不是想找：
        <button
          v-for="item in related"
          :key="item.word"
          class="chip"
          @click="choose(item.word)"
        >{{ item.word }}</button>
      </p>
      <p v-else class="state-sub">试试更短的英文前缀，或换一个中文关键词。</p>
    </div>

    <div v-else class="welcome">
      <p>输入英文单词查看音标、词性、中英释义与考纲标签；输入中文可反向查找单词。</p>
      <div class="welcome-chips">
        <button v-for="item in examples" :key="item" class="chip" @click="choose(item)">
          {{ item }}
        </button>
      </div>
    </div>

    <p class="hint">词典为离线只读数据，不会影响学习词库 · 发音按需合成并缓存</p>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { lookupDict, searchDict, suggestDict, getDictAudio, getDictStats } from '../api'

const HISTORY_KEY = 'vocab:dict-history'
const PAGE_SIZE = 20
const TAG_LABELS = {
  zk: '中考',
  gk: '高考',
  cet4: '四级',
  cet6: '六级',
  ky: '考研',
  toefl: '托福',
  ielts: '雅思',
  gre: 'GRE'
}
const CJK_RE = /[\u4e00-\u9fff]/
const EN_RE = /^[A-Za-z][A-Za-z'’.\- ]{0,63}$/
const examples = ['apple', 'resilient', 'abandon', '苹果', '放弃']

const route = useRoute()
const router = useRouter()

const keyword = ref('')
const query = ref('')
const entry = ref(null)
const results = ref([])
const total = ref(0)
const page = ref(1)
const loading = ref(false)
const loadingMore = ref(false)
const searched = ref(false)
const listQuery = ref('')
const related = ref([])
const suggestions = ref([])
const showSuggest = ref(false)
const activeIndex = ref(-1)
const stats = ref({ entries: 0 })
const history = ref([])
const playingWord = ref('')
const narrow = ref(window.innerWidth < 640)
const inputRef = ref(null)
const searchArea = ref(null)

let audioEl = null
let suggestTimer = null
let suggestSeq = 0
let seq = 0

const statsLabel = computed(() =>
  stats.value.entries ? stats.value.entries.toLocaleString('en-US') : '—'
)
const totalPages = computed(() =>
  total.value ? Math.ceil(total.value / PAGE_SIZE) : 1
)

const loadStats = async () => {
  try {
    const { data } = await getDictStats()
    stats.value = data
  } catch {
    /* 词典统计失败不影响查词 */
  }
}

const loadHistory = () => {
  try {
    const raw = JSON.parse(localStorage.getItem(HISTORY_KEY) || '[]')
    history.value = Array.isArray(raw) ? raw.slice(0, 20) : []
  } catch {
    history.value = []
  }
}

const addHistory = (word) => {
  const value = (word || '').trim()
  if (!value) return
  history.value = [value, ...history.value.filter(item => item !== value)].slice(0, 20)
  try {
    localStorage.setItem(HISTORY_KEY, JSON.stringify(history.value))
  } catch {
    /* ignore */
  }
}

const clearHistory = () => {
  history.value = []
  try {
    localStorage.removeItem(HISTORY_KEY)
  } catch {
    /* ignore */
  }
}

// 关闭联想框，并让尚未返回的旧请求失效，避免提交/按 Esc 后又被异步结果重新打开
const closeSuggestions = () => {
  showSuggest.value = false
  activeIndex.value = -1
  clearTimeout(suggestTimer)
  suggestTimer = null
  suggestSeq += 1
}

const canSuggest = (value) => Boolean(value) && !CJK_RE.test(value) && /^[A-Za-z]/.test(value)

const loadSuggestions = async (raw, token) => {
  const value = (raw || '').trim()
  if (!canSuggest(value)) {
    if (token === suggestSeq) {
      suggestions.value = []
      showSuggest.value = false
    }
    return
  }
  try {
    const { data } = await suggestDict({ q: value, limit: 8 })
    if (token !== suggestSeq) return
    // 保留完全匹配项：它由后端保证排第一，前端不能再过滤掉
    suggestions.value = data.slice(0, 8)
    // 不默认高亮第一项：直接回车应提交输入内容，只有方向键/悬停才选中联想项
    activeIndex.value = -1
    showSuggest.value = suggestions.value.length > 0
  } catch {
    if (token === suggestSeq) {
      suggestions.value = []
      showSuggest.value = false
    }
  }
}

const onInput = () => {
  clearTimeout(suggestTimer)
  const token = ++suggestSeq
  suggestions.value = []
  activeIndex.value = -1
  showSuggest.value = false
  if (!keyword.value.trim()) return
  suggestTimer = setTimeout(() => loadSuggestions(keyword.value, token), 160)
}

// 聚焦或再次点击输入框时，重新展示当前输入对应的联想；已有缓存先显示，再静默刷新
const onFocus = () => {
  const value = keyword.value.trim()
  if (!canSuggest(value)) {
    closeSuggestions()
    suggestions.value = []
    return
  }
  clearTimeout(suggestTimer)
  if (suggestions.value.length) {
    showSuggest.value = true
    activeIndex.value = -1
  }
  const token = ++suggestSeq
  suggestTimer = setTimeout(() => loadSuggestions(value, token), 80)
}

const moveSuggestion = (step) => {
  if (!suggestions.value.length) return
  showSuggest.value = true
  const next = activeIndex.value + step
  activeIndex.value = (next + suggestions.value.length) % suggestions.value.length
}

const onEnter = () => {
  if (showSuggest.value && activeIndex.value >= 0 && suggestions.value[activeIndex.value]) {
    choose(suggestions.value[activeIndex.value].word)
    return
  }
  // 未用方向键选中时，回车直接提交输入内容，并立即收起联想
  closeSuggestions()
  runSearch(keyword.value)
}

const reset = () => {
  keyword.value = ''
  query.value = ''
  entry.value = null
  results.value = []
  total.value = 0
  page.value = 1
  searched.value = false
  listQuery.value = ''
  related.value = []
  suggestions.value = []
  closeSuggestions()
  if (route.query.q) router.replace({ name: 'dict' })
}

const runSearch = async (raw, { push = true, keepList = false } = {}) => {
  const value = (raw || '').trim()
  if (!value) {
    reset()
    return
  }
  const current = ++seq
  keyword.value = value
  query.value = value
  closeSuggestions()
  loading.value = true
  searched.value = false
  entry.value = null
  results.value = []
  total.value = 0
  page.value = 1
  related.value = []
  if (!keepList) listQuery.value = ''
  if (push) router.replace({ name: 'dict', query: { q: value } })

  try {
    if (CJK_RE.test(value)) {
      const { data } = await searchDict({ q: value, page: 1, page_size: PAGE_SIZE })
      if (current !== seq) return
      results.value = data.items
      total.value = data.total
      page.value = 1
      searched.value = true
      if (data.total) addHistory(value)
    } else if (EN_RE.test(value)) {
      try {
        const { data } = await lookupDict(value)
        if (current !== seq) return
        entry.value = data
        addHistory(data.word)
        loadRelated(value)
      } catch (error) {
        if (current !== seq) return
        if (error?.response?.status !== 404) throw error
        searched.value = true
        loadRelated(value)
      }
    } else {
      searched.value = true
    }
  } catch {
    if (current === seq) searched.value = true
  } finally {
    if (current === seq) loading.value = false
  }
}

const loadRelated = async (value) => {
  try {
    const { data } = await suggestDict({ q: value, limit: 8 })
    related.value = data.filter(item => item.word.toLowerCase() !== value.toLowerCase()).slice(0, 6)
  } catch {
    related.value = []
  }
}

const choose = (word) => {
  runSearch(word)
}

const openEntry = (item) => {
  listQuery.value = query.value
  entry.value = item
  keyword.value = item.word
  query.value = item.word
  searched.value = true
  addHistory(item.word)
  router.replace({ name: 'dict', query: { q: item.word } })
  loadRelated(item.word)
}

const backToList = () => {
  const value = listQuery.value
  listQuery.value = ''
  if (value) runSearch(value, { keepList: true })
}

const loadMore = async () => {
  if (loadingMore.value || page.value >= totalPages.value) return
  const current = seq
  loadingMore.value = true
  try {
    const nextPage = page.value + 1
    const { data } = await searchDict({ q: query.value, page: nextPage, page_size: PAGE_SIZE })
    if (current !== seq) return
    results.value = results.value.concat(data.items)
    page.value = nextPage
  } catch {
    ElMessage.error('加载更多失败，请稍后重试')
  } finally {
    loadingMore.value = false
  }
}

const speakFallback = (word) => {
  if (!window.speechSynthesis) {
    ElMessage.warning('音频暂不可用')
    return
  }
  const utterance = new SpeechSynthesisUtterance(word)
  utterance.lang = 'en-US'
  window.speechSynthesis.cancel()
  window.speechSynthesis.speak(utterance)
}

const play = (word) => {
  if (audioEl) {
    audioEl.pause()
    audioEl.currentTime = 0
  }
  playingWord.value = word
  const audio = new Audio(getDictAudio(word))
  audioEl = audio
  audio.onended = () => {
    playingWord.value = ''
  }
  audio.onerror = () => {
    playingWord.value = ''
    speakFallback(word)
  }
  audio.play().catch(() => {
    playingWord.value = ''
    speakFallback(word)
  })
}

const stars = (count) => '★'.repeat(Math.max(1, Math.min(5, Number(count) || 0)))

const onResize = () => {
  narrow.value = window.innerWidth < 640
}

const onGlobalKey = (event) => {
  if (event.key !== '/') return
  const tag = (event.target?.tagName || '').toLowerCase()
  if (tag === 'input' || tag === 'textarea' || event.target?.isContentEditable) return
  event.preventDefault()
  inputRef.value?.focus()
}

const onDocClick = (event) => {
  if (searchArea.value && !searchArea.value.contains(event.target)) {
    closeSuggestions()
  }
}

watch(
  () => route.query.q,
  (value) => {
    const next = (value || '').toString().trim()
    if (!next) {
      if (query.value) reset()
      return
    }
    if (next !== query.value) runSearch(next, { push: false })
  },
  { immediate: true }
)

onMounted(() => {
  loadStats()
  loadHistory()
  window.addEventListener('resize', onResize)
  window.addEventListener('keydown', onGlobalKey)
  document.addEventListener('click', onDocClick)
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', onResize)
  window.removeEventListener('keydown', onGlobalKey)
  document.removeEventListener('click', onDocClick)
  clearTimeout(suggestTimer)
  suggestSeq += 1
  if (audioEl) audioEl.pause()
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

.search-area {
  position: relative;
  margin-bottom: 12px;
}

.search-wrap {
  position: relative;
}

.search {
  width: 100%;
  border: 1px solid var(--soft);
  background: var(--card);
  border-radius: 999px;
  padding: 12px 44px 12px 18px;
  font-size: 14.5px;
  font-family: inherit;
  color: var(--ink);
  box-shadow: var(--shadow);
  outline: none;
  transition: 0.16s;
}

.search:focus {
  border-color: var(--accent);
}

.search::placeholder {
  color: var(--muted);
}

.search-clear {
  position: absolute;
  top: 50%;
  right: 12px;
  transform: translateY(-50%);
  width: 26px;
  height: 26px;
  border: none;
  border-radius: 50%;
  background: var(--soft);
  color: var(--muted);
  font-size: 11px;
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
}

.search-clear:hover {
  background: var(--accent);
  color: #fff;
}

.suggest {
  position: absolute;
  top: calc(100% + 6px);
  left: 0;
  right: 0;
  z-index: 30;
  margin: 0;
  padding: 6px;
  list-style: none;
  background: var(--card);
  border: 1px solid var(--soft);
  border-radius: 14px;
  box-shadow: var(--shadow);
  max-height: 330px;
  overflow-y: auto;
}

.suggest li {
  display: flex;
  align-items: baseline;
  gap: 8px;
  padding: 8px 10px;
  border-radius: 9px;
  cursor: pointer;
  transition: 0.12s;
}

.suggest li.active,
.suggest li:hover {
  background: var(--hover);
}

.s-word {
  font-size: 13.5px;
  font-weight: 700;
  color: var(--ink);
}

.s-ipa {
  font-family: Cambria, 'Times New Roman', serif;
  font-size: 12px;
  color: var(--accent-2);
}

.s-cn {
  margin-left: auto;
  font-size: 11.5px;
  color: var(--muted);
  max-width: 55%;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}

.quick {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 18px;
  font-size: 12px;
}

.quick-label {
  color: var(--muted);
  font-size: 11.5px;
  margin-right: 2px;
}

.quick-empty {
  color: var(--muted);
  font-size: 11.5px;
}

.chip {
  border: 1px solid var(--soft);
  background: var(--card);
  color: var(--zh);
  border-radius: 999px;
  padding: 4px 11px;
  font-size: 11.5px;
  font-family: inherit;
  cursor: pointer;
  transition: 0.14s;
}

.chip:hover {
  border-color: var(--accent);
  color: var(--accent);
}

.chip.clear {
  color: var(--muted);
}

.state {
  text-align: center;
  color: var(--muted);
  font-size: 13.5px;
  padding: 46px 0;
}

.state p {
  margin: 0 0 10px;
}

.state-sub {
  font-size: 12.5px;
}

.state .chip,
.state-sub .chip {
  margin: 0 4px;
}

.welcome {
  text-align: center;
  color: var(--muted);
  font-size: 13px;
  padding: 34px 0 20px;
  line-height: 1.9;
}

.welcome-chips {
  display: flex;
  justify-content: center;
  flex-wrap: wrap;
  gap: 7px;
  margin-top: 14px;
}

.entry {
  background: var(--card);
  border: 1px solid var(--edge);
  border-radius: 16px;
  box-shadow: var(--shadow);
  padding: 20px 22px;
}

.back-link {
  border: none;
  background: none;
  color: var(--accent);
  font: inherit;
  font-size: 12px;
  cursor: pointer;
  padding: 0 0 10px;
}

.entry-head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 14px;
  flex-wrap: wrap;
}

.entry-title {
  display: flex;
  align-items: center;
  gap: 10px;
}

.entry-title h2 {
  margin: 0;
  font-size: 30px;
  letter-spacing: -0.02em;
  color: var(--ink);
  word-break: break-word;
}

.play-btn {
  width: 30px;
  height: 30px;
  border-radius: 50%;
  border: 1px solid var(--soft);
  background: var(--card);
  color: var(--accent);
  font-size: 10px;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  transition: 0.14s;
}

.play-btn:hover {
  border-color: var(--accent);
  background: var(--accent-soft);
}

.entry-ipa {
  font-family: Cambria, 'Times New Roman', serif;
  font-size: 15px;
  color: var(--accent-2);
  padding-bottom: 4px;
}

.form-tip {
  margin-left: 8px;
  font-family: 'Segoe UI', 'Microsoft YaHei', sans-serif;
  font-size: 11px;
  color: var(--muted);
}

.tag-row {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin: 14px 0 4px;
}

.tag {
  background: var(--accent-soft);
  color: var(--accent);
  border-radius: 5px;
  padding: 2px 8px;
  font-size: 10.5px;
  font-weight: 700;
}

.tag.plain {
  background: var(--hover);
  color: var(--muted);
  font-weight: 600;
}

.meaning {
  margin-top: 14px;
  display: grid;
  gap: 16px;
}

.label {
  font-size: 10.5px;
  letter-spacing: 0.12em;
  text-transform: uppercase;
  color: var(--muted);
  font-weight: 700;
  margin-bottom: 6px;
}

.cn-text {
  font-size: 15px;
  line-height: 1.85;
  color: var(--zh);
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 6px;
}

.pos {
  flex-shrink: 0;
  font-size: 11px;
  color: var(--accent-2);
  border: 1px solid var(--soft);
  border-radius: 999px;
  padding: 1px 7px;
}

.cn-body {
  white-space: pre-line;
}

.en-text {
  font-size: 13px;
  line-height: 1.75;
  color: var(--muted);
  white-space: pre-line;
}

.entry-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 14px;
  margin-top: 16px;
  padding-top: 12px;
  border-top: 1px dashed var(--soft);
  font-size: 11px;
  color: var(--muted);
}

.related {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 14px;
}

.related .label {
  margin: 0 2px 0 0;
}

.results-head {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  margin-bottom: 10px;
  font-size: 12.5px;
  color: var(--zh);
}

.results-head b {
  color: var(--accent);
}

.page-tip {
  color: var(--muted);
  font-size: 11.5px;
}

.results {
  background: var(--card);
  border: 1px solid var(--edge);
  border-radius: 14px;
  box-shadow: var(--shadow);
  overflow: hidden;
}

.result-row {
  padding: 12px 16px;
  border-bottom: 1px dashed var(--soft);
  cursor: pointer;
  transition: 0.14s;
}

.result-row:last-child {
  border-bottom: none;
}

.result-row:hover {
  background: var(--hover);
}

.r-top {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 8px;
}

.r-word {
  font-size: 15.5px;
  font-weight: 800;
  color: var(--ink);
}

.r-ipa {
  font-family: Cambria, 'Times New Roman', serif;
  font-size: 12px;
  color: var(--accent-2);
}

.r-cn {
  margin-top: 4px;
  font-size: 12.5px;
  line-height: 1.65;
  color: var(--zh);
  white-space: pre-line;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.more-wrap {
  display: flex;
  justify-content: center;
  margin-top: 16px;
}

.btn {
  border: 1px solid var(--soft);
  background: var(--card);
  color: var(--ink);
  border-radius: 999px;
  padding: 8px 20px;
  font-size: 12.5px;
  font-family: inherit;
  font-weight: 600;
  cursor: pointer;
  transition: 0.14s;
}

.btn:hover:not(:disabled) {
  border-color: var(--accent);
  color: var(--accent);
}

.btn:disabled {
  opacity: 0.55;
  cursor: default;
}

.hint {
  text-align: center;
  color: var(--muted);
  font-size: 11px;
  margin-top: 26px;
}

@media (max-width: 640px) {
  .page {
    padding: 24px 14px 64px;
  }

  .brand h1 {
    font-size: 23px;
  }

  .entry {
    padding: 16px;
  }

  .entry-title h2 {
    font-size: 25px;
  }

  .entry-head {
    align-items: flex-start;
  }

  .s-cn {
    display: -webkit-box;
    -webkit-line-clamp: 1;
    -webkit-box-orient: vertical;
    overflow: hidden;
  }

  .result-row {
    padding: 11px 13px;
  }
}
</style>
