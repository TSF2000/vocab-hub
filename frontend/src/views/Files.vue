<template>
  <div class="page">
    <header class="head">
      <div>
        <div class="kicker">LIBRARY · MATERIALS</div>
        <h1>文件下载</h1>
        <div class="muted">
          共 {{ files.length }} 个文件<span v-if="dirs.length"> · {{ dirs.length }} 个目录</span>
        </div>
      </div>
      <div v-if="isAdmin" class="head-actions">
        <button class="btn ghost" @click="openDirDialog('create')">＋ 新建目录</button>
      </div>
    </header>

    <div class="tools">
      <el-input
        v-model="query"
        class="file-search"
        placeholder="搜索文件名、导入人或目录名"
        clearable
      />
      <div class="tool-meta">
        <span v-if="keywords.length" class="result-count">命中 {{ resultCount }} 个文件</span>
        <button v-if="query" class="lnk" @click="query = ''">清除搜索</button>
      </div>
    </div>

    <div v-if="isAdmin && selectedNames.length" class="batch-bar">
      <span class="batch-count">
        已选 {{ selectedNames.length }} 个文件
        <em v-if="offResultCount">（其中 {{ offResultCount }} 个不在当前结果）</em>
      </span>
      <el-select v-model="batchDirId" class="batch-select" placeholder="目标目录">
        <el-option :value="0" label="未分类" />
        <el-option v-for="d in dirs" :key="d.id" :value="d.id" :label="d.name" />
      </el-select>
      <button class="btn primary" :disabled="batchRunning" @click="runBatchMove">
        {{ batchRunning ? '移动中…' : '移动到' }}
      </button>
      <button class="btn ghost" @click="clearSelection">取消选择</button>
    </div>

    <div class="dir-groups">
      <section v-for="g in groups" :key="g.key" class="dir-group">
        <div class="dir-head">
          <label v-if="isAdmin && g.files.length" class="group-check">
            <input
              type="checkbox"
              :checked="isGroupAllSelected(g)"
              @change="toggleGroupSelection(g)"
            />
          </label>
          <button class="dir-toggle" @click="toggleGroup(g.key)">
            <span class="dir-caret">{{ groupOpen(g) ? '▾' : '▸' }}</span>
            <span class="dir-name">{{ g.name }}</span>
            <span v-if="g.dirMatched" class="hit-tag">目录匹配</span>
            <span class="dir-count">{{ g.files.length }}</span>
          </button>
          <div v-if="isAdmin && g.id" class="dir-ops">
            <button class="lnk" @click="openDirDialog('rename', g)">改名</button>
            <button class="lnk danger" @click="confirmDeleteDir(g)">删除</button>
          </div>
        </div>

        <div v-show="groupOpen(g)" class="file-list">
          <article v-for="f in g.files" :key="f.name" class="file-card" :class="{ 'with-check': isAdmin }">
            <label v-if="isAdmin" class="file-check">
              <input type="checkbox" :checked="isSelected(f.name)" @change="toggleFile(f)" />
            </label>

            <div class="file-icon">{{ f.ext ? f.ext.toUpperCase() : 'FILE' }}</div>

            <div class="file-info">
              <div class="file-name-row">
                <span class="file-title">
                  <template v-for="(part, pi) in highlightParts(f.name)" :key="pi">
                    <mark v-if="part.hit">{{ part.text }}</mark>
                    <template v-else>{{ part.text }}</template>
                  </template>
                </span>
              </div>
              <div class="file-meta">
                <span>{{ formatSize(f.size) }}</span>
                <span v-if="wordCountOf(f)">{{ wordCountOf(f) }} 词</span>
                <span v-if="f.imported_by_name">导入人：{{ f.imported_by_name }}</span>
                <span v-if="importerHit(f)" class="hit-tag">导入人匹配</span>
              </div>
            </div>

            <div class="file-actions">
              <button class="mini" @click="previewFile(f)">预览</button>
              <button class="mini primary" @click="downloadFile(f)">下载</button>
              <el-dropdown v-if="isAdmin" trigger="click" @command="(cmd) => onFileCommand(cmd, f)">
                <button class="mini more-btn" aria-label="更多操作">⋯</button>
                <template #dropdown>
                  <el-dropdown-menu>
                    <el-dropdown-item command="move">移动</el-dropdown-item>
                    <el-dropdown-item command="delete" divided>删除</el-dropdown-item>
                  </el-dropdown-menu>
                </template>
              </el-dropdown>
            </div>
          </article>

          <div v-if="!g.files.length" class="empty">该目录还没有文件</div>
        </div>
      </section>

      <div v-if="!files.length && !keywords.length" class="empty-card">
        <strong>还没有资料文件</strong>
        <span>把文件放入 backend/data/files/ 后会出现在「未分类」；也可以先新建目录。</span>
      </div>
      <div v-else-if="keywords.length && !resultCount" class="empty-card">
        <strong>没有匹配「{{ query.trim() }}」的文件</strong>
        <button class="btn ghost" @click="query = ''">清除搜索</button>
      </div>
    </div>

    <p class="hint">新导入的文件归入所选目录；直接放入 backend/data/files/ 的文件会出现在「未分类」</p>

    <!-- 移动 / 改名 -->
    <el-dialog
      v-model="editDialog"
      title="移动或重命名文件"
      width="480px"
      class="del-dialog"
      append-to-body
      :close-on-click-modal="false"
    >
      <el-form label-position="top" @submit.prevent>
        <el-form-item label="目标目录">
          <el-select v-model="editDirId" style="width: 100%" placeholder="选择目录">
            <el-option :value="0" label="未分类" />
            <el-option v-for="d in dirs" :key="d.id" :value="d.id" :label="d.name" />
          </el-select>
        </el-form-item>
        <el-form-item label="文件名">
          <el-input v-model="editName" spellcheck="false" />
        </el-form-item>
        <div v-if="editError" class="form-error">{{ editError }}</div>
      </el-form>
      <template #footer>
        <div class="form-actions">
          <button class="btn ghost" @click="editDialog = false">取消</button>
          <button class="btn primary" :disabled="savingEdit" @click="submitEdit">
            {{ savingEdit ? '保存中…' : '保存' }}
          </button>
        </div>
      </template>
    </el-dialog>

    <!-- 新建 / 重命名目录 -->
    <el-dialog
      v-model="dirDialog"
      :title="dirMode === 'create' ? '新建目录' : '重命名目录'"
      width="420px"
      class="del-dialog"
      append-to-body
      :close-on-click-modal="false"
    >
      <el-form label-position="top" @submit.prevent>
        <el-form-item label="目录名">
          <el-input v-model="dirNameInput" spellcheck="false" maxlength="40" clearable />
        </el-form-item>
        <div v-if="dirError" class="form-error">{{ dirError }}</div>
      </el-form>
      <template #footer>
        <div class="form-actions">
          <button class="btn ghost" @click="dirDialog = false">取消</button>
          <button class="btn primary" :disabled="savingDir" @click="submitDir">
            {{ savingDir ? '保存中…' : '保存' }}
          </button>
        </div>
      </template>
    </el-dialog>

    <el-dialog
      v-model="batchResultDialog"
      title="批量移动结果"
      width="480px"
      class="del-dialog"
      append-to-body
    >
      <div v-if="batchResult" class="batch-result">
        <p class="del-title">
          目标目录：{{ batchResult.dir_name || '未分类' }}；
          成功移动 {{ batchResult.moved }} 个，已在目标目录 {{ batchResult.unchanged }} 个，失败
          {{ batchResult.failed }} 个。
        </p>
        <ul v-if="batchResult.results.some(r => !r.ok)" class="batch-fails">
          <li v-for="r in batchResult.results.filter(r => !r.ok)" :key="r.name">
            <b>{{ r.name }}</b>：{{ r.error }}
          </li>
        </ul>
      </div>
      <template #footer>
        <div class="form-actions">
          <button class="btn primary" @click="batchResultDialog = false">知道了</button>
        </div>
      </template>
    </el-dialog>

    <el-dialog
      v-model="delDialog"
      title="删除文件"
      width="480px"
      class="del-dialog"
      append-to-body
      :close-on-click-modal="false"
    >
      <div class="del-body">
        <p class="del-title">确定删除「{{ delTarget?.name }}」吗？文件将从磁盘上真实删除，不可恢复。</p>
        <p class="del-sub">该文件导入了 {{ delWordCount }} 个单词。</p>
        <el-radio-group v-model="delMode">
          <el-radio label="file">只删除文件，词库里的单词保留</el-radio>
          <el-radio label="all" :disabled="!delWordCount">
            连同这 {{ delWordCount }} 个单词及其熟词/错题标记一起删除
          </el-radio>
        </el-radio-group>
      </div>
      <template #footer>
        <div class="form-actions">
          <button class="btn ghost" @click="delDialog = false">取消</button>
          <button class="btn danger-solid" :disabled="deleting" @click="confirmDelete">
            {{ deleting ? '删除中…' : '确认删除' }}
          </button>
        </div>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, reactive } from 'vue'
import {
  getFiles,
  getSources,
  deleteFile,
  getFileDirs,
  createFileDir,
  renameFileDir,
  deleteFileDir,
  updateFile,
  batchMoveFiles
} from '../api'
import { isAdmin } from '../composables/auth'
import { ElMessage, ElMessageBox } from 'element-plus'

const UNCLASSIFIED = 0

const files = ref([])
const dirs = ref([])
const sourceCounts = ref({})
const collapsed = reactive({})
const query = ref('')

const selectedNames = ref([])
const batchDirId = ref(0)
const batchRunning = ref(false)
const batchResult = ref(null)
const batchResultDialog = ref(false)

const delDialog = ref(false)
const delTarget = ref(null)
const delMode = ref('file')
const deleting = ref(false)

const editDialog = ref(false)
const editTarget = ref(null)
const editDirId = ref(UNCLASSIFIED)
const editName = ref('')
const editError = ref('')
const savingEdit = ref(false)

const dirDialog = ref(false)
const dirMode = ref('create')
const dirTarget = ref(null)
const dirNameInput = ref('')
const dirError = ref('')
const savingDir = ref(false)

const keywords = computed(() => {
  const raw = query.value.trim().toLowerCase()
  return raw ? raw.split(/\s+/).filter(Boolean) : []
})

const matchesKeywords = (value) => {
  if (!keywords.value.length) return false
  const text = (value || '').toLowerCase()
  return keywords.value.every((word) => text.includes(word))
}

const fileMatches = (file) =>
  !keywords.value.length ||
  matchesKeywords(file.name) ||
  matchesKeywords(file.imported_by_name)

const importerHit = (file) =>
  keywords.value.length > 0 && matchesKeywords(file.imported_by_name)

const escapeRegExp = (value) => value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')

const highlightParts = (text) => {
  if (!keywords.value.length) return [{ text, hit: false }]
  const pattern = new RegExp(`(${keywords.value.map(escapeRegExp).join('|')})`, 'gi')
  return text
    .split(pattern)
    .filter(Boolean)
    .map((part) => ({
      text: part,
      hit: keywords.value.includes(part.toLowerCase())
    }))
}

const groups = computed(() => {
  const byDir = new Map()
  byDir.set(UNCLASSIFIED, {
    key: 'dir-0',
    id: 0,
    name: '未分类',
    files: []
  })
  dirs.value.forEach((d) => {
    byDir.set(d.id, { key: `dir-${d.id}`, id: d.id, name: d.name, files: [] })
  })
  files.value.forEach((f) => {
    const g = byDir.get(f.dir_id || 0) || byDir.get(UNCLASSIFIED)
    g.files.push(f)
  })
  const all = Array.from(byDir.values())
  if (!keywords.value.length) {
    return all.filter((g) => g.id !== UNCLASSIFIED || g.files.length > 0)
  }
  return all
    .map((g) => {
      const dirMatched = matchesKeywords(g.name)
      return {
        ...g,
        dirMatched,
        files: dirMatched ? g.files : g.files.filter(fileMatches)
      }
    })
    .filter((g) => g.files.length > 0)
})

const resultCount = computed(() =>
  groups.value.reduce((total, g) => total + g.files.length, 0)
)

const offResultCount = computed(() => {
  if (!keywords.value.length) return 0
  const visible = new Set(groups.value.flatMap((g) => g.files.map((f) => f.name)))
  return selectedNames.value.filter((name) => !visible.has(name)).length
})

const wordCountOf = (file) => sourceCounts.value[file.name] || 0

const delWordCount = computed(() =>
  delTarget.value ? sourceCounts.value[delTarget.value.name] || 0 : 0
)

const formatSize = (bytes) => {
  if (!bytes && bytes !== 0) return '—'
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`
}

const errorText = (err, fallback) => err?.response?.data?.detail || fallback

const groupOpen = (group) => keywords.value.length > 0 || !collapsed[group.key]

const toggleGroup = (key) => {
  if (!keywords.value.length) collapsed[key] = !collapsed[key]
}

const previewFile = (row) => {
  window.open(row.preview_url, '_blank')
}

const downloadFile = (row) => {
  const a = document.createElement('a')
  a.href = row.download_url
  a.download = ''
  document.body.appendChild(a)
  a.click()
  a.remove()
}

const onFileCommand = (command, file) => {
  if (command === 'move') openEdit(file)
  else if (command === 'delete') openDelete(file)
}

const load = async () => {
  try {
    const { data } = await getFiles()
    const collator = new Intl.Collator('zh-CN', { numeric: true, sensitivity: 'base' })
    files.value = [...data].sort((a, b) => collator.compare(a.name, b.name))
    const alive = new Set(data.map(f => f.name))
    selectedNames.value = selectedNames.value.filter(name => alive.has(name))
  } catch {
    ElMessage.warning('资料文件加载失败')
  }
}

const loadDirs = async () => {
  try {
    const { data } = await getFileDirs()
    dirs.value = data
  } catch {
    dirs.value = []
  }
}

const loadSourceCounts = async () => {
  try {
    const { data } = await getSources()
    const map = {}
    ;(data || []).forEach(item => {
      if (item.source) map[item.source] = item.count
    })
    sourceCounts.value = map
  } catch {
    sourceCounts.value = {}
  }
}

const reloadAll = async () => {
  await Promise.all([load(), loadDirs()])
  loadSourceCounts()
}

const isSelected = (name) => selectedNames.value.includes(name)

const toggleFile = (file) => {
  if (isSelected(file.name)) {
    selectedNames.value = selectedNames.value.filter(name => name !== file.name)
  } else {
    selectedNames.value = [...selectedNames.value, file.name]
  }
}

const clearSelection = () => {
  selectedNames.value = []
}

const isGroupAllSelected = (group) =>
  group.files.length > 0 && group.files.every(file => isSelected(file.name))

const toggleGroupSelection = (group) => {
  const next = new Set(selectedNames.value)
  const all = isGroupAllSelected(group)
  group.files.forEach((file) => {
    if (all) next.delete(file.name)
    else next.add(file.name)
  })
  selectedNames.value = Array.from(next)
}

const runBatchMove = async () => {
  if (!selectedNames.value.length) return
  batchRunning.value = true
  try {
    const { data } = await batchMoveFiles(selectedNames.value, batchDirId.value)
    batchResult.value = data
    batchResultDialog.value = true
    selectedNames.value = []
    await reloadAll()
  } catch (err) {
    ElMessage.error(errorText(err, '批量移动失败'))
  } finally {
    batchRunning.value = false
  }
}

const openEdit = (row) => {  editTarget.value = row
  editDirId.value = row.dir_id || UNCLASSIFIED
  editName.value = row.name
  editError.value = ''
  editDialog.value = true
}

const submitEdit = async () => {
  if (!editTarget.value) return
  const payload = {}
  const nextName = (editName.value || '').trim()
  if (editDirId.value !== (editTarget.value.dir_id || UNCLASSIFIED)) {
    payload.dir_id = editDirId.value
  }
  if (nextName && nextName !== editTarget.value.name) {
    payload.new_name = nextName
  }
  if (!Object.keys(payload).length) {
    editDialog.value = false
    return
  }
  savingEdit.value = true
  editError.value = ''
  try {
    await updateFile(editTarget.value.name, payload)
    ElMessage.success('已更新')
    editDialog.value = false
    await reloadAll()
  } catch (err) {
    editError.value = errorText(err, '保存失败')
  } finally {
    savingEdit.value = false
  }
}

const openDirDialog = (mode, group = null) => {
  dirMode.value = mode
  dirTarget.value = group
  dirNameInput.value = mode === 'rename' ? group.name : ''
  dirError.value = ''
  dirDialog.value = true
}

const submitDir = async () => {
  const name = (dirNameInput.value || '').trim()
  if (!name) {
    dirError.value = '目录名不能为空'
    return
  }
  savingDir.value = true
  dirError.value = ''
  try {
    if (dirMode.value === 'create') {
      await createFileDir(name)
      ElMessage.success(`已创建目录「${name}」`)
    } else if (dirTarget.value) {
      await renameFileDir(dirTarget.value.id, name)
      ElMessage.success('目录已改名')
    }
    dirDialog.value = false
    await reloadAll()
  } catch (err) {
    dirError.value = errorText(err, '保存失败')
  } finally {
    savingDir.value = false
  }
}

const confirmDeleteDir = async (group) => {
  try {
    await ElMessageBox.confirm(
      `确定删除目录「${group.name}」吗？目录必须为空。`,
      '删除目录',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' }
    )
  } catch {
    return
  }
  try {
    await deleteFileDir(group.id)
    ElMessage.success('目录已删除')
    await reloadAll()
  } catch (err) {
    ElMessage.error(errorText(err, '删除目录失败'))
  }
}

const openDelete = (row) => {
  delTarget.value = row
  delMode.value = 'file'
  delDialog.value = true
}

const confirmDelete = async () => {
  if (!delTarget.value) return
  const target = delTarget.value
  deleting.value = true
  try {
    const { data } = await deleteFile(target.name, delMode.value === 'all')
    const extra = data.deleted_words ? `，同时删除 ${data.deleted_words} 个单词` : ''
    ElMessage.success({
      message: `已删除「${target.name}」${extra}`,
      duration: 3000
    })
    delDialog.value = false
    await reloadAll()
  } catch (err) {
    ElMessage.error(errorText(err, '删除失败'))
  } finally {
    deleting.value = false
  }
}

onMounted(() => {
  reloadAll()
})
</script>

<style scoped>
.page {
  max-width: 860px;
  margin: 0 auto;
  padding: 34px 18px 80px;
}

.head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 20px;
  margin-bottom: 22px;
}

.head-actions {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.kicker {
  font-size: 11px;
  letter-spacing: 0.22em;
  text-transform: uppercase;
  color: var(--accent);
  font-weight: 700;
}

.head h1 {
  font-size: 27px;
  letter-spacing: -0.02em;
  margin: 8px 0 6px;
  font-weight: 800;
  color: var(--ink);
}

.head .muted {
  font-size: 12.5px;
  color: var(--muted);
}

.dir-groups {
  display: flex;
  flex-direction: column;
  gap: 18px;
}

.tools {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  margin: -4px 0 16px;
}

.file-search {
  width: 320px;
}

.tool-meta {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-left: auto;
}

.result-count {
  font-size: 12px;
  color: var(--muted);
}

.hit-tag {
  display: inline-block;
  padding: 1px 7px;
  border-radius: 999px;
  background: var(--accent-soft);
  color: var(--accent);
  font-size: 10.5px;
  font-weight: 700;
}

mark {
  background: var(--accent-soft);
  color: var(--accent);
  padding: 0 1px;
  border-radius: 3px;
}

.batch-count em {
  font-style: normal;
  font-weight: 500;
  color: var(--muted);
}

.dir-head {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 9px 12px;
  background: var(--card);
  border: 1px solid var(--soft);
  border-radius: 12px;
  margin-bottom: 10px;
}

.group-check {
  display: flex;
  align-items: center;
}

.group-check input,
.file-check input {
  width: 15px;
  height: 15px;
  accent-color: var(--accent);
  cursor: pointer;
}

.batch-bar {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  background: var(--accent-soft);
  border: 1px solid var(--edge);
  border-radius: 12px;
  padding: 10px 14px;
  margin-bottom: 16px;
}

.batch-count {
  font-size: 12.5px;
  font-weight: 700;
  color: var(--accent);
}

.batch-select {
  width: 180px;
}

.dir-toggle {
  display: flex;
  align-items: center;
  gap: 8px;
  background: transparent;
  border: none;
  padding: 0;
  cursor: pointer;
  color: var(--ink);
  font-family: inherit;
}

.dir-caret {
  font-size: 11px;
  color: var(--muted);
  width: 12px;
}

.dir-name {
  font-size: 14px;
  font-weight: 800;
  letter-spacing: -0.01em;
}

.dir-count {
  font-size: 11px;
  color: var(--muted);
  background: var(--accent-soft);
  color: var(--accent);
  border-radius: 999px;
  padding: 1px 8px;
  font-weight: 700;
}

.dir-ops {
  display: flex;
  gap: 12px;
  margin-left: auto;
  opacity: 0;
  transition: opacity 0.15s;
}

.dir-head:hover .dir-ops,
.dir-head:focus-within .dir-ops {
  opacity: 1;
}

.lnk {
  background: transparent;
  border: none;
  padding: 0;
  color: var(--accent-2);
  font-size: 12px;
  font-weight: 700;
  cursor: pointer;
  font-family: inherit;
}

.lnk:hover {
  text-decoration: underline;
}

.lnk.danger {
  color: #c94f4f;
}

.file-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.file-card {
  display: grid;
  grid-template-columns: 36px 1fr auto;
  align-items: center;
  gap: 14px;
  background: var(--card);
  border: 1px solid var(--soft);
  border-radius: 14px;
  padding: 12px 14px;
  box-shadow: var(--shadow-soft);
  transition: 0.16s;
}

.file-card:hover {
  border-color: var(--edge);
  box-shadow: var(--shadow);
  transform: translateY(-1px);
}

.file-card.with-check {
  grid-template-columns: 20px 36px 1fr auto;
}

.file-check {
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
}

.file-icon {
  width: 36px;
  height: 36px;
  border-radius: 10px;
  background: var(--accent-soft);
  color: var(--accent);
  font-size: 9.5px;
  font-weight: 800;
  letter-spacing: 0.04em;
  display: flex;
  align-items: center;
  justify-content: center;
}

.file-name-row {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 4px 10px;
}

.file-title {
  font-size: 15px;
  font-weight: 700;
  color: var(--ink);
}

.file-meta {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-top: 3px;
  font-size: 11.5px;
  color: var(--muted);
}

.file-actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  justify-content: flex-end;
}

.more-btn {
  min-width: 34px;
  font-size: 15px;
  line-height: 1;
  padding-bottom: 4px;
}

.del-title {
  font-size: 13.5px;
  color: var(--zh);
  line-height: 1.7;
  margin: 0;
}

.del-sub {
  font-size: 12px;
  color: var(--muted);
  margin: 6px 0 16px;
}

.batch-result .batch-fails {
  margin: 10px 0 0;
  padding-left: 18px;
  max-height: 240px;
  overflow: auto;
  font-size: 12px;
  color: #c94f4f;
  line-height: 1.8;
}

.empty {
  text-align: center;
  color: var(--muted);
  font-size: 13.5px;
  padding: 28px 0;
}

.empty-card {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
  padding: 38px 20px;
  border: 1px dashed var(--edge);
  border-radius: 14px;
  background: var(--card);
  color: var(--muted);
  text-align: center;
  font-size: 12.5px;
  line-height: 1.8;
}

.empty-card strong {
  font-size: 14px;
  color: var(--ink);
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

  .head {
    flex-direction: column;
    align-items: flex-start;
    gap: 12px;
  }

  .head h1 {
    font-size: 25px;
  }

  .file-actions .mini {
    padding: 6px 12px;
  }

  .form-actions {
    gap: 8px;
  }

  .form-actions .btn {
    flex: 1 1 0;
    justify-content: center;
    min-height: 38px;
  }

  .file-card {
    grid-template-columns: 36px 1fr;
    grid-template-areas:
      'icon info'
      'actions actions';
    row-gap: 10px;
  }

  .file-card.with-check {
    grid-template-columns: 20px 36px 1fr;
    grid-template-areas:
      'check icon info'
      'actions actions actions';
  }

  .file-check {
    grid-area: check;
  }

  .batch-bar .batch-select,
  .batch-bar .btn {
    flex: 1 1 auto;
  }

  .tools {
    align-items: stretch;
  }

  .file-search {
    width: 100%;
  }

  .tool-meta {
    margin-left: 0;
  }

  .dir-head {
    flex-wrap: wrap;
  }

  .dir-ops {
    opacity: 1;
  }

  .file-icon {
    grid-area: icon;
  }

  .file-info {
    grid-area: info;
  }

  .file-actions {
    grid-area: actions;
    justify-content: flex-end;
  }
}
</style>

<style>
.del-dialog {
  background: var(--card);
  border-radius: 14px;
}

.del-dialog .el-dialog__title {
  color: var(--ink);
  font-weight: 700;
  font-size: 16px;
}

.del-dialog .el-dialog__headerbtn .el-dialog__close {
  color: var(--muted);
}

.del-dialog .el-radio-group {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 10px;
}

.del-dialog .el-radio {
  margin-right: 0;
  color: var(--zh);
  font-size: 13px;
}

.del-dialog .el-radio.is-disabled .el-radio__label {
  color: var(--muted);
}
</style>
