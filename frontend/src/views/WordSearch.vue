<template>
  <div class="page">
    <header class="brand">
      <div class="kicker">{{ kicker }}</div>
      <h1>单词学习</h1>
      <div class="muted">点任意一行朗读 · 标熟加入熟词本 · 共 {{ total }} 词</div>
    </header>

    <section v-if="isLoggedIn" class="overview">
      <div v-if="isStudent && dailyPlan" class="daily-plan">
        <div class="dp-head">
          <div>
            <div class="dp-title">今日复习</div>
            <div class="dp-sub">
              {{ planLoading ? '正在准备…' : (planItems.length ? `${planItems.length} 个词` : '今天没有到期的错词') }}
            </div>
          </div>
          <span v-if="dailyPlan && planItems.length" class="dp-badge" :class="dailyPlan.mode">
            {{ dailyPlan.mode === 'model' ? '模型推荐' : '规则复习' }}
          </span>
        </div>
        <div v-if="planLoading" class="dp-loading">正在为你准备今天的复习…</div>
        <template v-else-if="dailyPlan && planItems.length">
          <div class="dp-words">
            <button
              v-for="item in visiblePlanItems"
              :key="item.word_id"
              class="dp-word"
              :title="item.reason"
              @click="router.push({ name: 'dict', query: { q: item.word } })"
            >{{ item.word }}</button>
            <button
              v-if="planItems.length > 5"
              class="dp-word dp-more"
              @click="planExpanded = !planExpanded"
            >{{ planExpanded ? '收起' : `+${planItems.length - 5}` }}</button>
          </div>
          <ul v-if="planExpanded" class="dp-reasons">
            <li v-for="item in planItems" :key="item.word_id">
              <b>{{ item.word }}</b><span>{{ item.reason }}</span>
            </li>
          </ul>
          <button class="btn primary dp-action" @click="startDailyPlan">
            {{ dailyPlan.status === 'completed' ? '再练一次（已完成）' : '开始今日复习' }}
          </button>
        </template>
        <template v-else>
          <div class="dp-empty">今天没有需要复习的词，去自由练习吧。</div>
          <button class="btn ghost dp-action" @click="router.push('/quiz')">去练习</button>
        </template>
      </div>
      <div class="overview-stats">
        <div class="ov-item">
          <b>{{ stats.today_answered }}</b>
          <span>今日已答</span>
        </div>
        <div class="ov-item">
          <b>{{ accuracyPercent }}%</b>
          <span>今日正确率</span>
        </div>
        <div class="ov-item">
          <b>{{ stats.due }}</b>
          <span>待复习</span>
        </div>
        <div class="ov-item">
          <b>{{ stats.streak_days }}</b>
          <span>连续学习</span>
        </div>
      </div>
      <button class="btn primary ov-action" :disabled="!stats.due" @click="goDueReview">
        {{ stats.due ? `复习今日错词（${stats.due}）` : '今日无待复习' }}
      </button>
    </section>

    <div class="toolbar">
      <div class="search-wrap">
        <input
          ref="searchInput"
          v-model="search"
          class="search"
          type="search"
          :placeholder="
            narrow
              ? '搜索单词、音标或中文释义…'
              : '搜索单词、音标或中文释义…（按 / 聚焦）'
          "
          autocomplete="off"
          spellcheck="false"
        />
        <button v-if="search" class="search-clear" title="清空" @click="clearSearch">✕</button>
      </div>

      <div class="letters">
        <button class="letter" :class="{ active: !letter }" @click="setLetter('')">全部</button>
        <button
          v-for="l in ALPHABET"
          :key="l"
          class="letter"
          :class="{ active: letter === l }"
          @click="setLetter(l)"
        >{{ l }}</button>
      </div>

      <div class="ctrl">
        <div class="ctrl-left">
          <el-select
            :model-value="selectedSources"
            class="filter-select"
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
          <button
            class="hide-familiar"
            :class="{ active: hideFamiliar }"
            :aria-pressed="hideFamiliar"
            :disabled="!isLoggedIn"
            :title="!isLoggedIn ? '登录后可隐藏熟词' : (hideFamiliar ? '点击显示已熟单词' : '点击隐藏已熟单词')"
            @click="toggleHideFamiliar"
          >
            <span class="tick">{{ hideFamiliar ? '✓' : '+' }}</span>
            隐藏熟词 ({{ familiarCount }})
          </button>
          <div class="count">共 <b>{{ total }}</b> 词</div>
        </div>
        <div class="ctrl-right">
          <div class="play-controls">
            <el-radio-group v-model="playMode" size="small">
              <el-radio-button value="en">只读单词</el-radio-button>
              <el-radio-button value="both">单词+中文</el-radio-button>
            </el-radio-group>
            <div class="interval-stepper" role="group" aria-label="连续播放间隔（秒）">
              <button
                type="button"
                class="interval-arrow"
                aria-label="减少 0.1 秒"
                title="-0.1 秒"
                @click="bumpInterval(-0.1)"
              >
                <svg viewBox="0 0 8 12" aria-hidden="true"><path d="M6.5 1 1.5 6l5 5" /></svg>
              </button>
              <div class="interval-value">{{ playIntervalLabel }}<span>秒</span></div>
              <button
                type="button"
                class="interval-arrow"
                aria-label="增加 0.1 秒"
                title="+0.1 秒"
                @click="bumpInterval(0.1)"
              >
                <svg viewBox="0 0 8 12" aria-hidden="true"><path d="M1.5 1 6.5 6l-5 5" /></svg>
              </button>
            </div>
          </div>
          <button class="btn ghost" @click="playAll">{{ playing ? '■ 停止播放' : '▶ 连续播放' }}</button>
        </div>
      </div>
    </div>

    <TransitionGroup
      name="word"
      tag="div"
      class="list"
      :class="{ fading: listFading, 'no-anim': bulkSwitching }"
    >
      <article
        v-for="row in words"
        :key="row.id"
        class="row"
        :class="{ playing: playingId === row.id, familiar: familiarIds.has(row.id) }"
        @click="playWord(row)"
      >
        <div class="w">
          <el-tooltip :content="sourceTip(row)" placement="top" :show-after="700">
            <div class="word-line">
              <span class="word-text">{{ row.word }}</span>
              <span class="speaker">🔊</span>
            </div>
          </el-tooltip>
        </div>

        <div class="ipa">{{ row.ipa }}</div>

        <div class="cn">
          <template v-if="row.senses && row.senses.length">
            <span v-for="(s, si) in row.senses" :key="si" class="sense">
              <em v-if="s.pos" class="pos">{{ s.pos }}</em>{{ (s.cn || []).join('，') }}<template v-if="si < row.senses.length - 1">；</template>
            </span>
          </template>
          <template v-else>
            <span v-if="posText(row)" class="pos">{{ posText(row) }}</span>
            <span>{{ row.cn }}</span>
          </template>
        </div>

        <div class="acts">
          <button
            class="mini"
            :class="{ on: rootsOpenId === row.id }"
            :title="rootsOpenId === row.id ? '收起词根词缀' : '查看词根词缀'"
            :aria-expanded="rootsOpenId === row.id"
            @click.stop="toggleRoots(row)"
          >{{ rootsOpenId === row.id ? '收起词根' : '词根' }}</button>
          <button
            class="mini"
            :class="{ on: familiarIds.has(row.id) }"
            :title="!isLoggedIn ? '登录后可标记熟词' : (familiarIds.has(row.id) ? '移出熟词本' : '加入熟词本')"
            @click.stop="toggleFamiliar(row)"
          >{{ familiarIds.has(row.id) ? '已熟' : '标熟' }}</button>
          <button v-if="isAdmin" class="mini" title="修改词性和词义" @click.stop="openEdit(row)">编辑</button>
          <button
            v-if="isAdmin && !row.example_en"
            class="mini"
            :disabled="isRegenBusy(row)"
            title="生成例句"
            @click.stop="regenerate(row)"
          >{{ regenLabel(row, '补例句') }}</button>
          <button class="play" :aria-label="`播放 ${row.word}`" @click.stop="playWord(row)">
            {{ playingId === row.id ? '❚❚' : '▶' }}
          </button>
        </div>

        <div v-if="regenState[row.id]" class="row-gen">
          <GenerationStatus
            :status="regenState[row.id].status"
            :error-code="regenState[row.id].error_code"
            :error-message="regenState[row.id].error_message"
            :queue-position="regenState[row.id].queue_position"
            :result="regenState[row.id].result"
            type-label="例句"
            :retry-busy="isRegenBusy(row)"
            @retry="regenerate(row)"
          />
        </div>

        <div v-if="row.example_en" class="eg">
          <div class="en">
            <span v-html="highlightExample(row)"></span>
            <button
              class="eg-play"
              :class="{ playing: examplePlayingId === row.id }"
              :title="examplePlayingId === row.id ? '停止朗读' : '朗读例句'"
              :aria-label="`朗读 ${row.word} 的例句`"
              @click.stop="playExample(row)"
            >{{ examplePlayingId === row.id ? '❚❚' : '🔊' }}</button>
          </div>
          <span v-if="row.example_zh" class="zh">{{ row.example_zh }}</span>
          <div class="eg-acts">
            <template v-if="isAdmin">
              <button
                class="del-eg regen-eg"
                :disabled="isRegenBusy(row)"
                :title="`用${exampleProvider === 'local' ? '本地模型' : '免费词典'}重新生成例句`"
                @click.stop="regenerate(row)"
              >{{ regenLabel(row, '换一个') }}</button>
              <button class="del-eg" title="删除例句" @click.stop="removeExample(row)">删除</button>
            </template>
          </div>
        </div>

        <div v-if="rootsOpenId === row.id" class="roots-block" @click.stop>
          <WordRootsCard v-bind="rootsProps(row)" />
        </div>
      </article>
    </TransitionGroup>

    <div v-if="!words.length && !listFading" class="empty">
      <template v-if="search">
        词库中没有找到「{{ search }}」
        <button class="dict-link" @click="openDict">在词典中查询 →</button>
      </template>
      <template v-else>没有匹配的单词</template>
    </div>

    <div v-if="words.length" class="pager">
      <el-pagination
        v-model:current-page="page"
        v-model:page-size="pageSize"
        :total="total"
        :page-sizes="[20, 50, 100, 200]"
        :pager-count="5"
        layout="total, prev, pager, next, sizes"
        @current-change="onPageChange"
        @size-change="reload"
      />
    </div>

    <p class="hint">点击单词即可发音 · 连续播放按当前筛选顺序往下读 · 悬停单词可查看完整来源</p>

    <el-dialog
      v-model="editDialog"
      title="编辑词性 / 词义"
      :width="narrow ? '92%' : '480px'"
      :close-on-click-modal="false"
      class="edit-dialog"
    >
      <div class="edit-word">{{ editRow?.word }}</div>
      <div class="edit-field">
        <label>词性</label>
        <div class="pos-tags">
          <button
            v-for="p in POS_OPTIONS"
            :key="p"
            type="button"
            class="pos-tag"
            :class="{ on: editPos.includes(p) }"
            @click="togglePos(p)"
          >{{ p }}</button>
        </div>
        <input
          v-model="editPosCustom"
          class="edit-input"
          placeholder="其它词性，逗号分隔（可留空）"
        />
      </div>
      <div class="edit-field">
        <label>词义</label>
        <textarea
          v-model="editCn"
          class="edit-input edit-textarea"
          rows="3"
          placeholder="中文释义"
        ></textarea>
      </div>
      <template #footer>
        <button class="btn ghost" @click="editDialog = false">取消</button>
        <button class="btn primary" :disabled="savingEdit" @click="saveEdit">
          {{ savingEdit ? '保存中…' : '保存' }}
        </button>
      </template>
    </el-dialog>

    <Transition name="toast">
      <div v-if="undoState" :key="undoState.seq" class="undo-toast" role="status">
        <span class="undo-text">已将 <b>{{ undoState.row.word }}</b> 移入熟词本</span>
        <button class="undo-btn" @click="undoFamiliar">撤销</button>
        <span class="undo-progress"></span>
      </div>
    </Transition>
  </div>
</template>

<script setup>
import { ref, computed, watch, nextTick, onMounted, onBeforeUnmount } from 'vue'
import { useRouter } from 'vue-router'
import { searchWords, getWordAudio, getCnAudio, getMarks, addMark, removeMark, getMarkCounts, getStatsOverview, clearExample, updateWord, createGenerationTasks, getGenerationTasks, getDailyPlan } from '../api'
import { isLoggedIn, isAdmin, authState } from '../composables/auth'
import WordRootsCard from '../components/WordRootsCard.vue'
import GenerationStatus from '../components/GenerationStatus.vue'
import { watchGenerationTask } from '../composables/generationTasks'
import {
  sourceOptions,
  selectedSources,
  sourceLabel,
  saveSelectedSources,
  loadSourceOptions
} from '../composables/sourceFilter'
import { ElMessage } from 'element-plus'

const ALPHABET = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'.split('')
const POS_OPTIONS = ['n.', 'v.', 'adj.', 'adv.', 'prep.', 'conj.', 'pron.', 'num.', 'phr.']
const router = useRouter()

const words = ref([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(50)
const search = ref('')
const letter = ref('')
const dedup = ref(false)
const searchInput = ref(null)
const narrow = ref(window.innerWidth < 640)
const onResize = () => {
  narrow.value = window.innerWidth < 640
}
const playingId = ref(null)
const examplePlayingId = ref(null)
const rootsOpenId = ref(null)
const familiarIds = ref(new Set())
const familiarCount = ref(0)
const stats = ref({ today_answered: 0, today_accuracy: 0, due: 0, streak_days: 0 })
const accuracyPercent = computed(() => (
  stats.value.today_answered ? Math.round(stats.value.today_accuracy * 100) : 0
))
const isStudent = computed(() => authState.user?.role === 'student')
const dailyPlan = ref(null)
const planItems = ref([])
const planLoading = ref(false)
const planExpanded = ref(false)
const visiblePlanItems = computed(() => (
  planExpanded.value ? planItems.value : planItems.value.slice(0, 5)
))

const loadDailyPlan = async () => {
  if (!isStudent.value) return
  planLoading.value = true
  try {
    const { data } = await getDailyPlan()
    dailyPlan.value = data.plan || null
    planItems.value = data.items || []
  } catch {
    dailyPlan.value = null
    planItems.value = []
  } finally {
    planLoading.value = false
  }
}

const startDailyPlan = () => {
  if (!dailyPlan.value) {
    router.push('/quiz')
    return
  }
  router.push({ path: '/quiz', query: { plan: dailyPlan.value.id } })
}

watch(isStudent, (value) => {
  if (value) loadDailyPlan()
}, { immediate: true })
const hideFamiliar = ref(
  isLoggedIn.value && localStorage.getItem('vocab:hide-familiar') === 'true'
)

const kicker = computed(() => `VOCABULARY · ${total.value} WORDS`)

const parsePos = (pos) => {
  if (Array.isArray(pos)) return pos
  try {
    return JSON.parse(pos || '[]')
  } catch {
    return []
  }
}

const posText = (row) => parsePos(row.pos).join('/')

const sourceTip = (row) => `来源：${row.source || '词库'} · 第 ${row.seq} 个`

const splitKin = (row) => {
  const fromData = row.roots_data?.kin
  if (Array.isArray(fromData) && fromData.length) return fromData
  return (row.kin || '')
    .split(/[,，;；]/)
    .map(item => item.trim())
    .filter(Boolean)
}

const rootsProps = (row) => ({
  parts: row.roots_data?.parts || [],
  explanation: row.roots_data?.explanation || '',
  kin: splitKin(row),
  rawRoots: row.roots || '',
  decomposable: row.roots_data?.decomposable === false
})

const toggleRoots = (row) => {
  rootsOpenId.value = rootsOpenId.value === row.id ? null : row.id
}

const listFading = ref(false)
const bulkSwitching = ref(false)
let bulkTimer = null
let wordsSeq = 0

// 整批替换时只保留淡入淡出，禁用行级滑出/回弹，避免大量离场行重叠
const loadWords = async () => {
  const seq = ++wordsSeq
  bulkSwitching.value = true
  rootsOpenId.value = null
  const params = {
    page: page.value,
    page_size: pageSize.value,
    search: search.value || undefined,
    letter: letter.value || undefined,
    dedup: dedup.value,
    sources: selectedSources.value.length ? selectedSources.value.join('\u0001') : undefined,
    exclude_familiar: (isLoggedIn.value && hideFamiliar.value) || undefined
  }
  try {
    const { data } = await searchWords(params)
    if (seq !== wordsSeq) return
    words.value = data.items
    total.value = data.total
  } finally {
    if (seq !== wordsSeq) return
    await nextTick()
    clearTimeout(bulkTimer)
    bulkTimer = setTimeout(() => {
      bulkSwitching.value = false
    }, 250)
  }
}

const reloadWithFade = async () => {
  listFading.value = true
  await new Promise(resolve => setTimeout(resolve, 120))
  try {
    await loadWords()
  } finally {
    listFading.value = false
  }
}

const onPageChange = () => {
  reloadWithFade()
}

const onSourcesChange = (list) => {
  saveSelectedSources(list)
  reload()
}

const loadFamiliar = async () => {
  if (!isLoggedIn.value) {
    familiarIds.value = new Set()
    return
  }
  try {
    const { data } = await getMarks('familiar')
    familiarIds.value = new Set(data.map(item => item.word_id))
  } catch {
    familiarIds.value = new Set()
  }
}

const requireLogin = () => {
  if (isLoggedIn.value) return true
  ElMessage.info('登录后可标记熟词')
  router.push({ path: '/login', query: { redirect: '/' } })
  return false
}

const toggleFamiliar = async (row) => {
  if (!requireLogin()) return
  const marked = familiarIds.value.has(row.id)
  if (!marked && hideFamiliar.value) {
    await markAndHide(row)
    return
  }
  try {
    if (marked) {
      await removeMark('familiar', row.id)
      familiarIds.value.delete(row.id)
      familiarCount.value = Math.max(0, familiarCount.value - 1)
    } else {
      await addMark('familiar', row.id)
      familiarIds.value.add(row.id)
      familiarCount.value += 1
    }
    familiarIds.value = new Set(familiarIds.value)
    ElMessage.success(marked ? '已移出熟词本' : '已加入熟词本')
  } catch {
    ElMessage.error('操作失败')
  }
}

const reload = () => {
  page.value = 1
  reloadWithFade()
}

const loadMarkCounts = async () => {
  if (!isLoggedIn.value) {
    familiarCount.value = 0
    return
  }
  try {
    const { data } = await getMarkCounts()
    familiarCount.value = data.familiar
  } catch {
    /* ignore */
  }
}

// ---------- hide familiar words ----------
const undoState = ref(null)
const undoSeq = ref(0)
let undoTimer = null

const clearUndoTimer = () => {
  if (undoTimer) clearTimeout(undoTimer)
  undoTimer = null
}

const showUndo = (row, index) => {
  clearUndoTimer()
  undoState.value = { row, index, seq: ++undoSeq.value }
  undoTimer = setTimeout(() => {
    undoState.value = null
    undoTimer = null
  }, 5000)
}

const markAndHide = async (row) => {
  try {
    await addMark('familiar', row.id)
  } catch {
    ElMessage.error('操作失败')
    return
  }
  const index = words.value.findIndex(item => item.id === row.id)
  if (index < 0) return
  words.value.splice(index, 1)
  total.value = Math.max(0, total.value - 1)
  familiarIds.value.add(row.id)
  familiarIds.value = new Set(familiarIds.value)
  familiarCount.value += 1
  showUndo(row, index)
}

const undoFamiliar = async () => {
  const state = undoState.value
  if (!state) return
  try {
    await removeMark('familiar', state.row.id)
  } catch {
    ElMessage.error('撤销失败')
    return
  }
  const index = Math.min(state.index, words.value.length)
  words.value.splice(index, 0, state.row)
  total.value += 1
  familiarIds.value.delete(state.row.id)
  familiarIds.value = new Set(familiarIds.value)
  familiarCount.value = Math.max(0, familiarCount.value - 1)
  clearUndoTimer()
  undoState.value = null
}

const stopPlaying = () => {
  if (!playing.value) return
  playing.value = false
  clearTimeout(playTimer)
  if (audioEl) audioEl.pause()
  playingId.value = null
}

const toggleHideFamiliar = () => {
  if (!requireLogin()) return
  hideFamiliar.value = !hideFamiliar.value
  localStorage.setItem('vocab:hide-familiar', String(hideFamiliar.value))
  stopPlaying()
  clearUndoTimer()
  undoState.value = null
  reload()
}

const setLetter = (l) => {
  letter.value = l
  reload()
}

const clearSearch = () => {
  search.value = ''
  reload()
}

const openDict = () => {
  const q = search.value.trim()
  router.push({ name: 'dict', query: q ? { q } : {} })
}

const goDueReview = () => {
  if (!stats.value.due) return
  router.push({ path: '/quiz', query: { due: '1' } })
}

const loadStats = async () => {
  if (!isLoggedIn.value) return
  try {
    const { data } = await getStatsOverview()
    stats.value = data
  } catch {
    /* 概览失败不影响词库浏览 */
  }
}

let searchTimer = null
watch(search, () => {
  clearTimeout(searchTimer)
  searchTimer = setTimeout(() => {
    page.value = 1
    loadWords()
  }, 280)
})

let audioEl = null
const playWord = (row) => {
  if (audioEl) {
    audioEl.pause()
    audioEl.currentTime = 0
  }
  audioEl = new Audio(getWordAudio(row.id))
  playingId.value = row.id
  examplePlayingId.value = null
  audioEl.onended = () => {
    playingId.value = null
  }
  audioEl.play().catch(() => {
    playingId.value = null
    ElMessage.warning('音频加载失败')
  })
}

const playMode = ref(localStorage.getItem('vocab:play-mode') || 'en')
const playInterval = ref(Number(localStorage.getItem('vocab:play-interval')) || 1.5)
watch(playMode, v => localStorage.setItem('vocab:play-mode', v))
watch(playInterval, v => localStorage.setItem('vocab:play-interval', String(v)))

const playIntervalLabel = computed(
  () => (Math.round(playInterval.value * 10) / 10).toFixed(1)
)

const bumpInterval = (delta) => {
  const next = Math.round((playInterval.value + delta) * 10) / 10
  playInterval.value = Math.min(10, Math.max(0.5, next))
}

const playing = ref(false)
let playTimer = null

const playSequence = (row) => new Promise((resolve) => {
  playingId.value = row.id
  examplePlayingId.value = null
  const done = () => {
    playingId.value = null
    playTimer = setTimeout(resolve, playInterval.value * 1000)
  }
  const enAudio = new Audio(getWordAudio(row.id))
  // 英文播放期间就预取中文音频，避免英文播完后才发请求造成停顿
  let zhAudio = playMode.value === 'both' && (row.cn || '').trim()
    ? new Audio(getCnAudio(row.id))
    : null
  if (zhAudio) {
    zhAudio.preload = 'auto'
    zhAudio.load()
  }
  enAudio.onended = () => {
    if (!zhAudio && playMode.value === 'both' && (row.cn || '').trim()) {
      zhAudio = new Audio(getCnAudio(row.id))
    }
    if (zhAudio) {
      zhAudio.onended = done
      zhAudio.onerror = done
      audioEl = zhAudio
      zhAudio.play().catch(done)
    } else {
      done()
    }
  }
  enAudio.onerror = done
  audioEl = enAudio
  enAudio.play().catch(done)
})

const playAll = async () => {
  if (playing.value) {
    clearTimeout(playTimer)
    playing.value = false
    if (audioEl) audioEl.pause()
    playingId.value = null
    ElMessage.info('已停止连续播放')
    return
  }
  playing.value = true
  ElMessage.info('开始连续播放，再次点击停止')
  for (let i = 0; i < words.value.length; i++) {
    if (!playing.value) break
    await playSequence(words.value[i])
  }
  playing.value = false
}

const playExample = (row) => {
  if (examplePlayingId.value === row.id) {
    if (audioEl) audioEl.pause()
    examplePlayingId.value = null
    return
  }
  if (playing.value) {
    playing.value = false
    clearTimeout(playTimer)
  }
  if (audioEl) {
    audioEl.pause()
    audioEl.currentTime = 0
  }
  audioEl = new Audio(`/api/words/${row.id}/example-audio`)
  playingId.value = null
  examplePlayingId.value = row.id
  audioEl.onended = () => {
    examplePlayingId.value = null
  }
  audioEl.onerror = () => {
    examplePlayingId.value = null
    ElMessage.warning('例句音频暂不可用')
  }
  audioEl.play().catch(() => {
    examplePlayingId.value = null
    ElMessage.warning('例句音频播放失败')
  })
}

const highlightExample = (row) => {
  const hw = row.example_hw || row.word
  const en = row.example_en
  if (!hw || !en) return en || ''
  const escaped = hw.trim().replace(/[.*+?^${}()|[\]\\]/g, '\\$&').replace(/\s+/g, '\\s+')
  return en.replace(new RegExp(`\\b${escaped}\\w*`, 'i'), '<b>$&</b>')
}

const removeExample = async (row) => {
  try {
    await clearExample(row.id)
    row.example_en = ''
    row.example_zh = ''
    row.example_hw = ''
    ElMessage.success({ message: '已删除例句', duration: 3000 })
  } catch {
    ElMessage.error('删除失败')
  }
}

// ---------- example regeneration ----------
const exampleProvider = ref(localStorage.getItem('vocab:example-provider') === 'api' ? 'api' : 'local')

const regenState = ref({})
const setRegen = (id, data) => {
  if (!data) {
    const next = { ...regenState.value }
    delete next[id]
    regenState.value = next
    return
  }
  regenState.value = { ...regenState.value, [id]: data }
}
const isRegenBusy = (row) => ['pending', 'running'].includes(regenState.value[row.id]?.status)
const regenLabel = (row, fallback) => {
  const status = regenState.value[row.id]?.status
  if (status === 'pending') return '排队中'
  if (status === 'running') return '生成中…'
  return fallback
}

const applyExample = (row, result) => {
  if (!result?.en) return
  row.example_en = result.en
  row.example_zh = result.zh || ''
  row.example_hw = row.example_hw || row.word
}

const regenerate = async (row) => {
  if (isRegenBusy(row)) return
  setRegen(row.id, { status: 'pending', queue_position: 1 })
  try {
    const { data } = await createGenerationTasks({
      type: 'examples',
      targets: [{ word_id: row.id }],
      provider: exampleProvider.value,
      force: true
    })
    const item = data.tasks?.[0]
    if (!item) {
      setRegen(row.id, null)
      return
    }
    if (!item.id) {
      applyExample(row, item.result)
      setRegen(row.id, { ...item, status: 'succeeded' })
      ElMessage.success({ message: '例句已更新', duration: 2000 })
      return
    }
    setRegen(row.id, item)
    watchGenerationTask(item.id, {
      onUpdate: (task) => setRegen(row.id, task),
      onFinish: (task) => {
        setRegen(row.id, task)
        if (task.status === 'succeeded') {
          applyExample(row, task.result)
          if (task.result?.degraded) {
            ElMessage.warning('本地模型不可用，已用免费词典生成')
          } else {
            ElMessage.success({ message: '例句已更新', duration: 2000 })
          }
        } else if (task.error_code === 'model_unconfigured') {
          ElMessage.warning('未配置本地模型，请到设置页配置')
        } else if (task.status !== 'cancelled') {
          ElMessage.error(task.error_message || '生成失败，可重试')
        }
      },
      onTimeout: () => {
        ElMessage.info('后台仍在生成，稍后重新生成即可')
      }
    })
  } catch (e) {
    setRegen(row.id, null)
    ElMessage.error(e?.response?.data?.detail || '生成失败')
  }
}

// ---------- edit pos / meaning ----------
const editDialog = ref(false)
const editRow = ref(null)
const editPos = ref([])
const editPosCustom = ref('')
const editCn = ref('')
const savingEdit = ref(false)

const openEdit = (row) => {
  const pos = parsePos(row.pos)
  editRow.value = row
  editPos.value = pos.filter(p => POS_OPTIONS.includes(p))
  editPosCustom.value = pos.filter(p => !POS_OPTIONS.includes(p)).join(', ')
  editCn.value = row.cn || ''
  editDialog.value = true
}

const togglePos = (p) => {
  const i = editPos.value.indexOf(p)
  if (i >= 0) editPos.value.splice(i, 1)
  else editPos.value.push(p)
}

const saveEdit = async () => {
  const row = editRow.value
  if (!row) return
  const custom = editPosCustom.value.split(/[,，、/]/).map(s => s.trim()).filter(Boolean)
  const pos = [...new Set([...editPos.value, ...custom])]
  const cn = editCn.value.trim()
  savingEdit.value = true
  try {
    await updateWord(row.id, {
      word: row.word,
      ipa: row.ipa || '',
      pos,
      cn,
      roots: row.roots || '',
      roots_data: row.roots_data || null,
      kin: row.kin || '',
      example_en: row.example_en || '',
      example_zh: row.example_zh || '',
      example_hw: row.example_hw || ''
    })
    row.pos = pos
    row.cn = cn
    editDialog.value = false
    ElMessage.success('已保存')
  } catch {
    ElMessage.error('保存失败')
  } finally {
    savingEdit.value = false
  }
}

const onKeydown = (e) => {
  if (e.key !== '/') return
  const tag = document.activeElement?.tagName
  if (tag === 'INPUT' || tag === 'TEXTAREA') return
  e.preventDefault()
  searchInput.value?.focus()
}

const regenWatchers = new Map()

const watchRegen = (row, task) => {
  setRegen(row.id, task)
  const previous = regenWatchers.get(task.id)
  if (previous) previous()
  regenWatchers.set(
    task.id,
    watchGenerationTask(task.id, {
      onUpdate: (item) => setRegen(row.id, item),
      onFinish: (item) => {
        setRegen(row.id, item)
        if (item.status === 'succeeded') {
          applyExample(row, item.result)
          if (item.result?.degraded) ElMessage.warning('本地模型不可用，已用免费词典生成')
        }
      }
    })
  )
}

const restoreRegenTasks = async () => {
  if (!isAdmin.value || !words.value.length) return
  try {
    const [pending, running] = await Promise.all([
      getGenerationTasks({ status: 'pending', page_size: 200 }),
      getGenerationTasks({ status: 'running', page_size: 200 })
    ])
    const items = [...(pending.data.items || []), ...(running.data.items || [])].filter(
      (item) => item.type === 'examples' && item.subject_id
    )
    const visible = new Map(words.value.map((row) => [row.id, row]))
    for (const item of items) {
      const row = visible.get(item.subject_id)
      if (row) watchRegen(row, item)
    }
  } catch {
    // Best effort only; tasks keep running on the server.
  }
}

onMounted(async () => {
  await loadSourceOptions()
  await loadWords()
  restoreRegenTasks()
  loadFamiliar()
  loadMarkCounts()
  loadStats()
  window.addEventListener('keydown', onKeydown)
  window.addEventListener('resize', onResize)
})

onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKeydown)
  window.removeEventListener('resize', onResize)
  regenWatchers.forEach((stop) => stop())
  regenWatchers.clear()
  clearUndoTimer()
  clearTimeout(bulkTimer)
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

.overview {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 14px;
  margin: 16px 0 4px;
  padding: 12px 16px;
  background: var(--card);
  border: 1px solid var(--edge);
  border-radius: 14px;
  box-shadow: var(--shadow);
}

.daily-plan {
  width: 100%;
  padding: 12px 14px;
  border: 1px solid var(--soft);
  border-radius: 12px;
  background: linear-gradient(135deg, var(--accent-soft), transparent 70%);
}

.dp-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}

.dp-title {
  font-size: 13px;
  font-weight: 800;
  color: var(--ink);
}

.dp-sub {
  margin-top: 2px;
  font-size: 11.5px;
  color: var(--muted);
}

.dp-badge {
  padding: 2px 9px;
  border-radius: 999px;
  background: var(--hover);
  color: var(--muted);
  font-size: 10.5px;
  font-weight: 700;
}

.dp-badge.model {
  background: rgba(46, 160, 67, 0.12);
  color: #2ea043;
}

.dp-loading,
.dp-empty {
  margin-top: 10px;
  color: var(--muted);
  font-size: 12px;
}

.dp-words {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 10px;
}

.dp-word {
  padding: 3px 10px;
  border: 1px solid var(--soft);
  border-radius: 999px;
  background: var(--card);
  color: var(--ink);
  font-family: inherit;
  font-size: 12px;
  cursor: pointer;
}

.dp-word:hover {
  border-color: var(--accent);
  color: var(--accent);
}

.dp-more {
  color: var(--muted);
}

.dp-reasons {
  margin: 8px 0 0;
  padding: 0;
  list-style: none;
  display: grid;
  gap: 4px;
}

.dp-reasons li {
  display: flex;
  gap: 8px;
  font-size: 11.5px;
  color: var(--muted);
}

.dp-reasons b {
  color: var(--ink);
}

.dp-action {
  margin-top: 10px;
  height: 32px;
  padding: 0 14px;
  font-size: 12px;
}

.overview-stats {
  display: flex;
  flex: 1;
  gap: 26px;
}

.ov-item {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.ov-item b {
  font-size: 19px;
  line-height: 1.1;
  color: var(--ink);
  font-variant-numeric: tabular-nums;
}

.ov-item span {
  font-size: 11px;
  color: var(--muted);
}

.ov-action {
  flex: 0 0 auto;
  height: 34px;
  padding: 0 14px;
  font-size: 12.5px;
}

.ov-action:disabled {
  opacity: 0.55;
  cursor: default;
}

.toolbar {
  position: sticky;
  top: 56px;
  z-index: 20;
  padding: 12px 0 10px;
  background: linear-gradient(180deg, var(--bg) 72%, transparent);
}

.search-wrap {
  position: relative;
  margin-bottom: 10px;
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
  right: 8px;
  top: 50%;
  transform: translateY(-50%);
  border: none;
  background: transparent;
  font-size: 15px;
  color: var(--muted);
  cursor: pointer;
  padding: 6px 10px;
  line-height: 1;
}

.search-clear:hover {
  color: var(--accent);
}

.letters {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  align-items: center;
}

.letter {
  border: 1px solid var(--soft);
  background: var(--card);
  border-radius: 7px;
  min-width: 28px;
  height: 28px;
  padding: 0 7px;
  font-size: 12px;
  color: var(--zh);
  cursor: pointer;
  font-family: inherit;
  font-weight: 600;
  transition: 0.16s;
  display: inline-flex;
  align-items: center;
  justify-content: center;
}

.letter:hover {
  border-color: var(--accent);
  color: var(--accent);
  background: var(--accent-soft);
}

.letter.active {
  background: var(--accent);
  border-color: var(--accent);
  color: #fff;
}

.ctrl {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  margin: 14px 2px 8px;
  flex-wrap: wrap;
  padding-top: 12px;
  border-top: 1px solid var(--soft);
}

.ctrl-left {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.ctrl-right {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  justify-content: flex-end;
  margin-left: auto;
  flex: 0 0 auto;
}

.ctrl-right > * {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  height: 32px;
}

.play-controls {
  display: flex;
  align-items: center;
  gap: 8px;
  height: auto;
  min-height: 32px;
}

.play-controls :deep(.el-radio-button__inner) {
  font-size: 12px;
  padding: 6px 10px;
}

.play-controls :deep(.el-radio-button__orig-radio:checked + .el-radio-button__inner) {
  background: var(--accent);
  border-color: var(--accent);
  box-shadow: -1px 0 0 0 var(--accent);
}

.interval-stepper {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  height: 32px;
  padding: 3px 4px;
  background: var(--card);
  border: 1px solid var(--soft);
  border-radius: 999px;
  box-shadow: var(--shadow);
}

.interval-arrow {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 24px;
  padding: 0;
  border: none;
  border-radius: 999px;
  background: transparent;
  color: var(--muted);
  cursor: pointer;
  transition: color 0.16s, background 0.16s, transform 0.1s;
}

.interval-arrow svg {
  width: 7px;
  height: 11px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.8;
  stroke-linecap: round;
  stroke-linejoin: round;
}

.interval-arrow:hover {
  color: var(--accent);
  background: var(--accent-soft);
}

.interval-arrow:active {
  transform: scale(0.9);
}

.interval-value {
  display: flex;
  align-items: baseline;
  justify-content: center;
  gap: 2px;
  min-width: 34px;
  font-size: 13px;
  font-weight: 700;
  line-height: 1;
  color: var(--ink);
  font-variant-numeric: tabular-nums;
}

.interval-value span {
  font-size: 10px;
  font-weight: 600;
  color: var(--muted);
}

.count {
  font-size: 12px;
  color: var(--muted);
  white-space: nowrap;
  padding: 5px 11px;
  background: var(--accent-soft);
  border-radius: 999px;
  line-height: 1;
  height: 32px;
  display: inline-flex;
  align-items: center;
  gap: 4px;
}

.count b {
  color: var(--accent);
  font-size: 14px;
  font-weight: 700;
}

.ctrl-left :deep(.filter-select .el-select__wrapper) {
  min-height: 32px;
}

.hide-familiar {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 32px;
  padding: 0 13px;
  border: 1px solid var(--soft);
  border-radius: 999px;
  background: transparent;
  color: var(--zh);
  font-family: inherit;
  font-size: 12px;
  font-weight: 600;
  white-space: nowrap;
  cursor: pointer;
  transition: 0.16s;
}

.hide-familiar:hover {
  border-color: var(--edge);
}

.hide-familiar .tick {
  font-size: 11px;
  opacity: 0.75;
}

.hide-familiar.active {
  background: var(--accent);
  border-color: var(--accent);
  color: #fff;
}

.hide-familiar.active .tick {
  opacity: 1;
}

.btn {
  border: none;
  border-radius: 999px;
  cursor: pointer;
  font-family: inherit;
  font-size: 13px;
  padding: 9px 18px;
  font-weight: 700;
  transition: 0.16s;
}

.btn.ghost {
  background: var(--card);
  border: 1px solid var(--soft);
  color: var(--accent-2);
  height: 32px;
  padding: 0 16px;
  display: inline-flex;
  align-items: center;
}

.btn.ghost:hover {
  border-color: var(--accent-2);
}

.btn.primary {
  background: var(--accent);
  color: #fff;
}

.btn.primary:disabled {
  opacity: 0.6;
  cursor: default;
}

.edit-word {
  font-size: 20px;
  font-weight: 800;
  color: var(--ink);
  letter-spacing: -0.01em;
  margin-bottom: 14px;
}

.edit-field {
  margin-bottom: 16px;
}

.edit-field label {
  display: block;
  font-size: 12px;
  font-weight: 700;
  color: var(--muted);
  margin-bottom: 7px;
}

.pos-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 8px;
}

.pos-tag {
  border: 1px solid var(--soft);
  background: var(--card);
  color: var(--accent-2);
  border-radius: 999px;
  padding: 4px 11px;
  font-size: 12px;
  font-family: inherit;
  cursor: pointer;
  transition: 0.14s;
}

.pos-tag.on {
  background: var(--accent-soft);
  border-color: var(--accent);
  color: var(--accent);
  font-weight: 700;
}

.edit-input {
  width: 100%;
  box-sizing: border-box;
  border: 1px solid var(--soft);
  background: var(--card);
  border-radius: 10px;
  padding: 9px 12px;
  font-size: 13.5px;
  font-family: inherit;
  color: var(--ink);
  outline: none;
  transition: 0.16s;
}

.edit-input:focus {
  border-color: var(--accent);
}

.edit-textarea {
  resize: vertical;
  line-height: 1.6;
}

.list {
  position: relative;
  display: flex;
  flex-direction: column;
  gap: 8px;
  transition: opacity 0.16s ease;
}

.list.fading {
  opacity: 0;
}

.list.no-anim .row,
.list.no-anim .row.word-leave-active,
.list.no-anim .row.word-enter-active,
.list.no-anim .word-move {
  transition: none !important;
}

.list .word-move {
  transition: transform 0.32s cubic-bezier(0.34, 1.56, 0.64, 1);
}

.list .row.word-leave-active {
  position: absolute;
  left: 0;
  right: 0;
  z-index: 1;
  transition: transform 0.26s ease, opacity 0.26s ease;
}

.list .row.word-leave-to {
  transform: translateX(48px);
  opacity: 0;
}

.list .row.word-enter-active {
  transition: transform 0.32s cubic-bezier(0.34, 1.56, 0.64, 1), opacity 0.2s ease;
}

.list .row.word-enter-from {
  transform: translateX(48px);
  opacity: 0;
}

.row {
  display: grid;
  grid-template-columns: minmax(150px, 1fr) minmax(92px, 0.8fr) minmax(160px, 1.8fr) auto;
  gap: 4px 16px;
  align-items: center;
  cursor: pointer;
  background: var(--card);
  border: 1px solid var(--soft);
  border-radius: 12px;
  padding: 11px 14px;
  transition: 0.14s;
}

.row:hover {
  border-color: var(--edge);
  transform: translateY(-1px);
}

.row.playing {
  border-color: var(--accent);
  box-shadow: 0 0 0 2px var(--accent-soft);
}

.row.familiar {
  border-left: 3px solid var(--accent-2);
  padding-left: 11px;
}

.w {
  min-width: 0;
}

.word-line {
  display: flex;
  align-items: baseline;
  gap: 6px;
}

.word-text {
  font-size: 17px;
  font-weight: 700;
  letter-spacing: -0.01em;
  color: var(--ink);
  word-break: break-word;
}

.w .speaker {
  font-size: 11px;
  color: var(--accent);
  opacity: 0.45;
}

.row:hover .w .speaker,
.row.playing .w .speaker {
  opacity: 1;
}

.ipa {
  font-family: Cambria, 'Times New Roman', serif;
  font-size: 13px;
  color: var(--accent-2);
}

.cn {
  font-size: 13.5px;
  color: var(--zh);
  line-height: 1.55;
}

.cn .pos {
  font-size: 12px;
  color: var(--accent-2);
  margin-right: 5px;
}

.acts {
  display: flex;
  align-items: center;
  gap: 8px;
}

.mini {
  border: 1px solid var(--soft);
  background: transparent;
  color: var(--accent-2);
  border-radius: 999px;
  padding: 5px 11px;
  font-size: 11.5px;
  font-weight: 600;
  font-family: inherit;
  cursor: pointer;
  white-space: nowrap;
  transition: 0.14s;
}

.mini:hover {
  border-color: var(--accent);
  color: var(--accent);
}

.mini.on {
  background: var(--accent-soft);
  border-color: var(--accent-2);
  color: var(--accent-2);
  font-weight: 700;
}

.play {
  width: 32px;
  height: 32px;
  border-radius: 50%;
  border: 1px solid var(--soft);
  background: var(--card);
  color: var(--accent);
  cursor: pointer;
  font-size: 11px;
  display: flex;
  align-items: center;
  justify-content: center;
  transition: 0.14s;
}

.row:hover .play {
  border-color: var(--accent);
}

.row.playing .play {
  background: var(--accent);
  border-color: var(--accent);
  color: #fff;
}

.eg {
  position: relative;
  grid-column: 1 / -1;
  margin-top: 7px;
  padding-top: 8px;
  border-top: 1px dashed var(--soft);
}

.roots-block {
  grid-column: 1 / -1;
}

.eg-play {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  vertical-align: middle;
  width: 20px;
  height: 20px;
  margin-left: 5px;
  border-radius: 50%;
  border: 1px solid var(--soft);
  background: var(--card);
  color: var(--accent);
  font-size: 9px;
  line-height: 1;
  cursor: pointer;
  transition: 0.14s;
}

.eg-play:hover {
  border-color: var(--accent);
}

.eg-play.playing {
  background: var(--accent);
  border-color: var(--accent);
  color: #fff;
}

.eg-acts {
  position: absolute;
  top: 6px;
  right: 0;
  display: flex;
  align-items: center;
  gap: 10px;
}

.del-eg {
  padding: 0 2px;
  border: none;
  background: none;
  font-size: 11px;
  color: var(--muted);
  cursor: pointer;
  opacity: 0;
  transition: 0.15s;
}

.del-eg:disabled {
  cursor: default;
  opacity: 0.7;
}

.row-gen {
  margin-top: 2px;
}

.eg:hover .del-eg,
.eg-acts:focus-within .del-eg {
  opacity: 1;
}

.del-eg:hover {
  color: #c94f4f;
}

.regen-eg:hover {
  color: var(--accent);
}

.eg .en {
  padding-right: 80px;
  font-size: 12.5px;
  color: var(--zh);
  line-height: 1.6;
}

.eg .en :deep(b) {
  color: var(--accent);
  font-weight: 700;
  background: var(--accent-soft);
  border-radius: 3px;
  padding: 0 2px;
}

.eg .zh {
  display: block;
  font-size: 12px;
  color: var(--muted);
  margin-top: 1px;
}

.empty {
  text-align: center;
  color: var(--muted);
  font-size: 13.5px;
  padding: 40px 0;
}

.dict-link {
  margin-left: 8px;
  border: none;
  background: none;
  color: var(--accent);
  font: inherit;
  font-weight: 700;
  cursor: pointer;
  padding: 0;
  text-decoration: underline;
  text-underline-offset: 3px;
}

.pager {
  display: flex;
  justify-content: center;
  margin-top: 18px;
}

.pager :deep(.el-pagination) {
  --el-color-primary: var(--accent);
  --el-text-color-primary: var(--zh);
  --el-text-color-regular: var(--muted);
  font-size: 12.5px;
}

.hint {
  text-align: center;
  font-size: 11.5px;
  color: var(--muted);
  margin-top: 26px;
  line-height: 1.9;
}

/* ---------------- undo toast ---------------- */
.undo-toast {
  position: fixed;
  left: 50%;
  bottom: 32px;
  z-index: 3000;
  display: flex;
  align-items: center;
  gap: 14px;
  min-width: 260px;
  max-width: 90vw;
  padding: 12px 16px 14px;
  border: 1px solid var(--edge);
  border-radius: 12px;
  background: var(--card);
  color: var(--zh);
  box-shadow: var(--shadow);
  transform: translateX(-50%);
  overflow: hidden;
}

.undo-text {
  flex: 1;
  font-size: 13px;
  line-height: 1.4;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.undo-text b {
  font-weight: 700;
  color: var(--accent);
}

.undo-btn {
  flex-shrink: 0;
  border: 1px solid var(--accent);
  border-radius: 999px;
  background: var(--accent);
  color: var(--card);
  font-family: inherit;
  font-size: 12.5px;
  font-weight: 700;
  padding: 5px 15px;
  cursor: pointer;
  transition: 0.16s;
}

.undo-btn:hover {
  opacity: 0.88;
}

.undo-btn:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}

.undo-progress {
  position: absolute;
  left: 0;
  bottom: 0;
  height: 2px;
  width: 100%;
  background: var(--accent);
  transform-origin: left center;
  animation: undo-countdown 5s linear forwards;
}

@keyframes undo-countdown {
  from {
    transform: scaleX(1);
  }
  to {
    transform: scaleX(0);
  }
}

.toast-enter-active {
  transition: transform 0.24s cubic-bezier(0.34, 1.4, 0.64, 1), opacity 0.2s ease;
}

.toast-leave-active {
  transition: transform 0.2s ease, opacity 0.2s ease;
}

.toast-enter-from,
.toast-leave-to {
  transform: translate(-50%, 18px);
  opacity: 0;
}

.toast-enter-to,
.toast-leave-from {
  transform: translate(-50%, 0);
  opacity: 1;
}

@media (prefers-reduced-motion: reduce) {
  .list .word-move,
  .list .row.word-leave-active,
  .list .row.word-enter-active,
  .toast-enter-active,
  .toast-leave-active {
    transition-duration: 0.01ms;
  }

  .undo-progress {
    animation: none;
  }
}

@media (max-width: 640px) {
  .page {
    padding: 22px 14px 56px;
  }

  .brand h1 {
    font-size: 29px;
  }

  .overview {
    flex-direction: column;
    align-items: stretch;
    gap: 10px;
    margin-top: 12px;
    padding: 12px 14px;
  }

  .overview-stats {
    justify-content: space-between;
    gap: 10px;
  }

  .ov-item b {
    font-size: 17px;
  }

  .ov-action {
    width: 100%;
    height: 38px;
  }

  .toolbar {
    position: static;
    padding-top: 4px;
  }

  .search {
    font-size: 16px;
    padding: 12px 40px 12px 16px;
  }

  .letters {
    flex-wrap: wrap;
    gap: 6px;
  }

  .letter {
    flex: 0 0 auto;
    min-width: 30px;
    height: 30px;
    padding: 0 6px;
    font-size: 12px;
  }

  .ctrl {
    flex-wrap: wrap;
    gap: 10px;
    margin: 12px 0 6px;
  }

  .ctrl-left {
    flex: 1 1 100%;
    width: 100%;
    min-width: 0;
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto;
    align-items: center;
    gap: 10px;
  }

  .ctrl-left .filter-select {
    width: 100%;
    min-width: 0;
  }

  .count {
    justify-self: end;
  }

  .ctrl-right {
    width: 100%;
    justify-content: flex-end;
    gap: 8px;
    margin-left: 0;
  }

  .ctrl-right > * {
    height: 32px;
  }

  .count {
    white-space: nowrap;
    height: 32px;
    padding: 5px 11px;
  }

  .row {
    grid-template-columns: 1fr auto;
    gap: 6px 12px;
    padding: 11px 12px;
  }

  .ipa,
  .cn {
    grid-column: 1 / -1;
  }

  .ipa:empty {
    display: none;
  }

  .acts {
    grid-column: 2;
    grid-row: 1;
    justify-self: end;
    gap: 6px;
    flex-wrap: wrap;
    justify-content: flex-end;
  }

  .mini {
    padding: 5px 9px;
  }

  .del-eg {
    opacity: 1;
  }

  .eg {
    grid-column: 1 / -1;
  }

  .word-text {
    font-size: 16px;
  }

  .pager {
    padding-top: 12px;
  }
}
</style>
