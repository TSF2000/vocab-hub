<template>
  <div class="roots-card" @click.stop>
    <GenerationStatus
      v-if="status && status !== 'succeeded'"
      class="card-gen"
      :status="status"
      :error-code="errorCode"
      :error-message="errorMessage"
      :queue-position="queuePosition"
      type-label="词根"
      @retry="$emit('retry')"
    />
    <template v-if="parts.length">
      <div class="parts">
        <div v-for="(part, i) in parts" :key="`${part.type}-${part.text}-${i}`" class="part">
          <span class="kind" :class="part.type">{{ typeLabel(part.type) }}</span>
          <span class="form">{{ displayForm(part) }}</span>
          <span v-if="part.meaning" class="meaning">{{ part.meaning }}</span>
        </div>
      </div>

      <p v-if="explanation" class="explain">{{ explanation }}</p>

      <div v-if="kin.length" class="kin-row">
        <span class="kin-label">同族词</span>
        <button
          v-for="item in kin"
          :key="item"
          type="button"
          class="kin-chip"
          :class="{ active: activeKin === item }"
          @click.stop="showKin(item)"
        >{{ item }}</button>
      </div>

      <div v-if="activeKin" class="kin-detail">
        <template v-if="kinLoading">查询中…</template>
        <template v-else-if="kinDetail">
          <b class="kin-word">{{ kinDetail.word }}</b>
          <span v-if="kinDetail.ipa" class="kin-ipa">{{ kinDetail.ipa }}</span>
          <span class="kin-cn">{{ kinDetail.cn || '暂无释义' }}</span>
        </template>
        <span v-else class="kin-empty">{{ kinError || '词库未收录该词' }}</span>
      </div>
    </template>

    <div v-else-if="decomposable" class="empty">单纯词，暂无可拆解词根</div>

    <div v-else-if="rawRoots" class="raw">
      <div class="raw-label">词根词缀</div>
      <div class="raw-text">{{ rawRoots }}</div>
    </div>

    <div v-else class="empty">暂无词根数据</div>
  </div>
</template>

<script setup>
import { ref } from 'vue'
import { lookupDict, searchWords } from '../api'
import GenerationStatus from './GenerationStatus.vue'

const props = defineProps({
  parts: { type: Array, default: () => [] },
  explanation: { type: String, default: '' },
  kin: { type: Array, default: () => [] },
  rawRoots: { type: String, default: '' },
  decomposable: { type: Boolean, default: false },
  status: { type: String, default: '' },
  errorCode: { type: String, default: '' },
  errorMessage: { type: String, default: '' },
  queuePosition: { type: Number, default: 0 }
})

defineEmits(['retry'])

const TYPE_LABELS = { prefix: '前缀', root: '词根', suffix: '后缀' }
const cache = new Map()

const activeKin = ref('')
const kinLoading = ref(false)
const kinDetail = ref(null)
const kinError = ref('')

const typeLabel = (type) => TYPE_LABELS[type] || '成分'

const displayForm = (part) => {
  const text = (part.text || '').trim().replace(/^-+|-+$/g, '')
  if (!text) return ''
  if (part.type === 'prefix') return `${text}-`
  if (part.type === 'suffix') return `-${text}`
  return text
}

const fetchFromLibrary = async (word, key) => {
  const { data } = await searchWords({ search: word, page: 1, page_size: 5 })
  const exact = (data.items || []).find(
    item => (item.word || '').trim().toLowerCase() === key
  )
  if (!exact) return null
  return { word: exact.word, ipa: exact.ipa || '', cn: exact.cn || '' }
}

const fetchFromDict = async (word) => {
  try {
    const { data } = await lookupDict(word)
    return { word: data.word || word, ipa: data.ipa || '', cn: data.cn || '' }
  } catch (error) {
    if (error?.response?.status === 404) return null
    throw error
  }
}

const showKin = async (word) => {
  if (activeKin.value === word) {
    activeKin.value = ''
    kinDetail.value = null
    kinError.value = ''
    return
  }
  activeKin.value = word
  kinError.value = ''
  const key = word.trim().toLowerCase()
  if (cache.has(key)) {
    kinDetail.value = cache.get(key)
    return
  }
  kinLoading.value = true
  kinDetail.value = null
  let libraryFailed = false
  try {
    let detail = null
    try {
      detail = await fetchFromLibrary(word, key)
    } catch {
      libraryFailed = true
    }
    if (!detail) detail = await fetchFromDict(key)
    if (detail) {
      cache.set(key, detail)
      kinDetail.value = detail
    } else {
      kinError.value = libraryFailed ? '释义查询失败' : '词库未收录该词'
    }
  } catch {
    kinError.value = '释义查询失败'
  } finally {
    kinLoading.value = false
  }
}
</script>

<style scoped>
.roots-card {
  margin-top: 8px;
  padding: 11px 13px;
  border: 1px dashed var(--edge);
  border-radius: 10px;
  background: var(--accent-soft);
  cursor: default;
}

.card-gen {
  margin-bottom: 6px;
}

.parts {
  display: flex;
  flex-wrap: wrap;
  gap: 7px;
}

.part {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 9px;
  border: 1px solid var(--soft);
  border-radius: 999px;
  background: var(--card);
  font-size: 12px;
  color: var(--zh);
}

.kind {
  padding: 1px 6px;
  border-radius: 999px;
  font-size: 10px;
  font-weight: 700;
  line-height: 1.6;
  background: var(--soft);
  color: var(--muted);
}

.kind.prefix {
  background: rgba(79, 107, 237, 0.12);
  color: var(--accent-2);
}

.kind.root {
  background: var(--accent-soft);
  color: var(--accent);
}

.kind.suffix {
  background: rgba(63, 164, 106, 0.14);
  color: #3fa46a;
}

.form {
  font-weight: 700;
  color: var(--ink);
}

.meaning {
  color: var(--muted);
}

.explain {
  margin: 8px 0 0;
  font-size: 11.5px;
  line-height: 1.7;
  color: var(--muted);
}

.kin-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  margin-top: 8px;
}

.kin-label {
  font-size: 10.5px;
  font-weight: 700;
  color: var(--muted);
}

.kin-chip {
  border: 1px solid var(--soft);
  background: var(--card);
  color: var(--accent-2);
  border-radius: 999px;
  padding: 3px 9px;
  font-size: 11.5px;
  font-family: inherit;
  cursor: pointer;
  transition: 0.14s;
}

.kin-chip:hover,
.kin-chip.active {
  border-color: var(--accent);
  color: var(--accent);
  background: var(--accent-soft);
}

.kin-detail {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 6px;
  margin-top: 7px;
  padding: 7px 10px;
  border-radius: 8px;
  background: var(--card);
  font-size: 12px;
  color: var(--zh);
}

.kin-word {
  color: var(--ink);
}

.kin-ipa {
  font-family: Cambria, 'Times New Roman', serif;
  font-size: 11.5px;
  color: var(--accent-2);
}

.kin-empty {
  color: var(--muted);
}

.raw-label {
  font-size: 10.5px;
  font-weight: 700;
  color: var(--muted);
  margin-bottom: 4px;
}

.raw-text {
  font-size: 12.5px;
  line-height: 1.7;
  color: var(--zh);
}

.empty {
  font-size: 12px;
  color: var(--muted);
}
</style>
