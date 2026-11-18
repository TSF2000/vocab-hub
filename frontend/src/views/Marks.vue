<template>
  <div class="page">
    <header class="brand">
      <div class="kicker">REVIEW · BOOK</div>
      <h1>复习本</h1>
      <div class="muted">熟词本 {{ familiar.length }} 词 · 错题本 {{ wrong.length }} 词 · 错词需手动移出</div>
    </header>

    <div v-if="dueCount" class="due-banner">
      <div class="due-copy">
        <b>今日待复习 {{ dueCount }}</b>
        <span>到期的错词会自动回到复习队列</span>
      </div>
      <button class="btn primary" @click="startDueReview">开始复习</button>
    </div>

    <div class="tabs">
      <button class="tab" :class="{ active: tab === 'familiar' }" @click="switchTab('familiar')">
        熟词本 <span class="badge">{{ familiar.length }}</span>
      </button>
      <button class="tab" :class="{ active: tab === 'wrong' }" @click="switchTab('wrong')">
        错题本 <span class="badge">{{ wrong.length }}</span>
      </button>
      <div class="tab-spacer"></div>
      <button
        v-if="tab === 'wrong' && wrong.length"
        class="btn danger"
        :disabled="loading"
        @click="clearWrong"
      >清空错题本</button>
    </div>

    <div class="rows">
      <article v-for="item in paged" :key="item.word_id" class="row" @click="play(item)">
        <div class="main">
          <div class="line">
            <span class="word">{{ item.word }}</span>
            <span v-if="item.ipa" class="ipa">{{ item.ipa }}</span>
            <span class="speaker">🔊</span>
          </div>
          <div class="cn">
            <span v-if="posText(item)" class="pos">{{ posText(item) }}</span>
            <span>{{ item.cn }}</span>
          </div>
          <div class="meta">
            <span>{{ shortSource(item) }} · {{ item.seq }}</span>
            <span v-if="tab === 'familiar' && item.last_at">加入于 {{ shortTime(item.last_at) }}</span>
            <span v-if="tab === 'wrong'" class="wrong-meta">
              错 {{ item.wrong_count }} 次 · 最近 {{ shortTime(item.last_at) }}
            </span>
          </div>
        </div>
        <div class="actions">
          <button
            class="mini"
            :class="{ on: rootsOpenId === item.word_id }"
            :title="rootsOpenId === item.word_id ? '收起词根词缀' : '查看词根词缀'"
            :aria-expanded="rootsOpenId === item.word_id"
            @click.stop="toggleRoots(item)"
          >{{ rootsOpenId === item.word_id ? '收起词根' : '词根' }}</button>
          <button
            v-if="tab === 'wrong'"
            class="mini"
            :class="{ on: familiarIds.has(item.word_id) }"
            :title="familiarIds.has(item.word_id) ? '已在熟词本' : '同时加入熟词本'"
            @click.stop="markFamiliar(item)"
          >{{ familiarIds.has(item.word_id) ? '已熟' : '标熟' }}</button>
          <button class="mini danger" @click.stop="removeItem(item)">移出</button>
        </div>

        <div v-if="rootsOpenId === item.word_id" class="roots-block" @click.stop>
          <WordRootsCard v-bind="rootsProps(item)" />
        </div>
      </article>

      <div v-if="!loading && !currentList.length" class="empty">
        {{ tab === 'familiar' ? '熟词本还是空的，去单词学习页点「标熟」加入' : '错题本还是空的，练习中答错的单词会自动记入' }}
      </div>
      <div v-if="loading" class="empty">加载中…</div>
    </div>

    <div v-if="currentList.length > pageSize" class="pager">
      <el-pagination
        v-model:current-page="page"
        :page-size="pageSize"
        :total="currentList.length"
        :pager-count="5"
        layout="total, prev, pager, next"
        @current-change="rootsOpenId = null"
      />
    </div>

    <p class="hint">熟词本用于练习时过滤已掌握的单词 · 错题答对后仍保留，可在错题本手动移出</p>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { getMarks, addMark, removeMark, clearWrongMarks, getMarkCounts, getWordAudio } from '../api'
import { ElMessage, ElMessageBox } from 'element-plus'
import WordRootsCard from '../components/WordRootsCard.vue'

const router = useRouter()
const tab = ref('familiar')
const familiar = ref([])
const wrong = ref([])
const dueCount = ref(0)
const familiarIds = ref(new Set())
const loading = ref(false)
const page = ref(1)
const rootsOpenId = ref(null)
const pageSize = 20

const currentList = computed(() => (tab.value === 'familiar' ? familiar.value : wrong.value))
const paged = computed(() => {
  const start = (page.value - 1) * pageSize
  return currentList.value.slice(start, start + pageSize)
})

const parsePos = (pos) => {
  if (Array.isArray(pos)) return pos
  try {
    return JSON.parse(pos || '[]')
  } catch {
    return []
  }
}

const posText = (item) => parsePos(item.pos).join('/')

const shortSource = (item) => (item.source || '词库').replace(/\.(html?|pdf|txt|md)$/i, '')

const shortTime = (value) => (value || '').slice(0, 16)

const splitKin = (item) => {
  const fromData = item.roots_data?.kin
  if (Array.isArray(fromData) && fromData.length) return fromData
  return (item.kin || '')
    .split(/[,，;；]/)
    .map(value => value.trim())
    .filter(Boolean)
}

const rootsProps = (item) => ({
  parts: item.roots_data?.parts || [],
  explanation: item.roots_data?.explanation || '',
  kin: splitKin(item),
  rawRoots: item.roots || ''
})

const toggleRoots = (item) => {
  rootsOpenId.value = rootsOpenId.value === item.word_id ? null : item.word_id
}

const load = async () => {
  loading.value = true
  rootsOpenId.value = null
  try {
    const [fam, wr] = await Promise.all([getMarks('familiar'), getMarks('wrong')])
    familiar.value = fam.data
    wrong.value = wr.data
    familiarIds.value = new Set(fam.data.map(item => item.word_id))
    loadDueCount()
  } catch {
    ElMessage.error('加载复习本失败')
  } finally {
    loading.value = false
  }
}

const loadDueCount = async () => {
  try {
    const { data } = await getMarkCounts()
    dueCount.value = data.due || 0
  } catch {
    dueCount.value = 0
  }
}

const startDueReview = () => {
  router.push({ path: '/quiz', query: { due: '1' } })
}

const switchTab = (key) => {
  tab.value = key
  page.value = 1
  rootsOpenId.value = null
}

const play = (item) => {
  const audio = new Audio(getWordAudio(item.word_id))
  audio.play().catch(() => ElMessage.warning('音频加载失败'))
}

const removeItem = async (item) => {
  const kind = tab.value
  try {
    await removeMark(kind, item.word_id)
    if (kind === 'familiar') {
      familiar.value = familiar.value.filter(x => x.word_id !== item.word_id)
      familiarIds.value.delete(item.word_id)
      familiarIds.value = new Set(familiarIds.value)
      ElMessage.success('已移出熟词本')
    } else {
      wrong.value = wrong.value.filter(x => x.word_id !== item.word_id)
      loadDueCount()
      ElMessage.success('已移出错题本')
    }
    const maxPage = Math.max(1, Math.ceil(currentList.value.length / pageSize))
    if (page.value > maxPage) page.value = maxPage
    rootsOpenId.value = null
  } catch {
    ElMessage.error('操作失败')
  }
}

const markFamiliar = async (item) => {
  if (!familiarIds.value.has(item.word_id)) {
    try {
      await addMark('familiar', item.word_id)
      familiarIds.value.add(item.word_id)
      familiarIds.value = new Set(familiarIds.value)
    } catch {
      ElMessage.error('操作失败')
      return
    }
  }
  ElMessage.success('已加入熟词本')
}

const clearWrong = async () => {
  try {
    await ElMessageBox.confirm('确定清空错题本吗？该操作不可恢复。', '清空错题本', {
      confirmButtonText: '清空',
      cancelButtonText: '取消',
      type: 'warning'
    })
  } catch {
    return
  }
  try {
    await clearWrongMarks()
    wrong.value = []
    dueCount.value = 0
    page.value = 1
    ElMessage.success('错题本已清空')
  } catch {
    ElMessage.error('清空失败')
  }
}

onMounted(load)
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

.due-banner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin: 16px 0 14px;
  padding: 13px 16px;
  background: var(--accent-soft);
  border: 1px solid var(--edge);
  border-radius: 14px;
}

.due-copy {
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.due-copy b {
  font-size: 14px;
  color: var(--ink);
}

.due-copy span {
  font-size: 11.5px;
  color: var(--muted);
}

.due-banner .btn {
  flex: 0 0 auto;
  height: 34px;
}

.tabs {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 14px;
}

.tab {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  border: 1px solid var(--soft);
  background: var(--card);
  color: var(--zh);
  border-radius: 999px;
  padding: 8px 16px;
  font-size: 13px;
  font-weight: 600;
  font-family: inherit;
  cursor: pointer;
  transition: 0.16s;
}

.tab:hover {
  border-color: var(--edge);
}

.tab.active {
  color: var(--accent);
  border-color: var(--accent);
  background: var(--accent-soft);
  font-weight: 700;
}

.badge {
  font-size: 11px;
  padding: 1px 7px;
  border-radius: 999px;
  background: var(--soft);
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}

.tab.active .badge {
  background: var(--accent);
  color: #fff;
}

.tab-spacer {
  flex: 1;
}

.rows {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.row {
  display: grid;
  grid-template-columns: 1fr auto;
  gap: 12px;
  align-items: center;
  padding: 12px 14px;
  background: var(--card);
  border: 1px solid var(--soft);
  border-radius: 12px;
  cursor: pointer;
  transition: 0.14s;
}

.roots-block {
  grid-column: 1 / -1;
}

.row:hover {
  border-color: var(--edge);
  transform: translateY(-1px);
}

.line {
  display: flex;
  align-items: baseline;
  gap: 7px;
  flex-wrap: wrap;
}

.word {
  font-size: 16.5px;
  font-weight: 700;
  color: var(--ink);
}

.ipa {
  font-family: Cambria, 'Times New Roman', serif;
  font-size: 12.5px;
  color: var(--accent-2);
}

.speaker {
  font-size: 11px;
  color: var(--accent);
  opacity: 0.4;
}

.row:hover .speaker {
  opacity: 1;
}

.cn {
  margin-top: 3px;
  font-size: 13px;
  color: var(--zh);
  line-height: 1.55;
}

.cn .pos {
  font-size: 12px;
  color: var(--accent-2);
  margin-right: 5px;
}

.meta {
  margin-top: 5px;
  display: flex;
  flex-wrap: wrap;
  gap: 4px 12px;
  font-size: 10.5px;
  color: var(--muted);
  opacity: 0.9;
}

.wrong-meta {
  color: #c9584f;
}

.actions {
  display: flex;
  gap: 8px;
}

.mini {
  border: 1px solid var(--soft);
  background: transparent;
  color: var(--accent-2);
  border-radius: 999px;
  padding: 5px 12px;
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

.mini.danger {
  color: #c94f4f;
}

.mini.danger:hover {
  border-color: #c94f4f;
}

.btn {
  border: 1px solid var(--soft);
  background: var(--card);
  color: var(--zh);
  border-radius: 999px;
  padding: 8px 16px;
  font-size: 12.5px;
  font-weight: 600;
  font-family: inherit;
  cursor: pointer;
  transition: 0.16s;
}

.btn.danger {
  color: #c94f4f;
}

.btn.danger:hover {
  border-color: #c94f4f;
}

.empty {
  text-align: center;
  color: var(--muted);
  font-size: 13.5px;
  padding: 40px 0;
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

@media (max-width: 640px) {
  .page {
    padding: 22px 12px 56px;
  }

  .brand h1 {
    font-size: 25px;
  }

  .row {
    grid-template-columns: 1fr;
  }

  .actions {
    justify-content: flex-end;
    flex-wrap: wrap;
  }
}
</style>
