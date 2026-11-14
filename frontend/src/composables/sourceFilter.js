import { ref } from 'vue'
import { getSources } from '../api'

// Shared state: the study page and the quiz page both read/write this selection.
const STORAGE_KEY = 'vocab-hub-sources'

export const sourceOptions = ref([])
export const selectedSources = ref([])

export const sourceLabel = (source) => source || '手动添加'

const readSaved = () => {
  try {
    const saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || '[]')
    return Array.isArray(saved) ? saved.filter(x => typeof x === 'string') : []
  } catch {
    return []
  }
}

export const saveSelectedSources = (list) => {
  selectedSources.value = Array.isArray(list) ? list : []
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(selectedSources.value))
  } catch {
    /* ignore quota errors */
  }
}

/** Load source files and restore the remembered selection (dropping vanished files). */
export const loadSourceOptions = async () => {
  try {
    const { data } = await getSources()
    sourceOptions.value = (data || []).filter(item => item.source && item.count)
  } catch {
    sourceOptions.value = []
  }
  const valid = new Set(sourceOptions.value.map(item => item.source))
  const kept = readSaved().filter(s => valid.has(s))
  selectedSources.value = kept
  return sourceOptions.value
}
