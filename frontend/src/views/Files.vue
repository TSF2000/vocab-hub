<template>
  <div class="page">
    <header class="brand">
      <div class="kicker">LIBRARY · MATERIALS</div>
      <h1>文件下载</h1>
      <div class="muted">共 {{ files.length }} 个文件 · 可在线预览或下载原文件</div>
    </header>

    <div class="file-list">
      <article v-for="(f, i) in files" :key="f.name" class="file-card">
        <div class="file-index">{{ i + 1 }}</div>

        <div class="file-icon">{{ f.ext ? f.ext.toUpperCase() : 'FILE' }}</div>

        <div class="file-info">
          <div class="file-name-row">
            <span class="file-title">{{ f.name }}</span>
          </div>
          <div class="file-meta">
            <span>{{ formatSize(f.size) }}</span>
            <span v-if="f.imported_by_name">导入人：{{ f.imported_by_name }}</span>
          </div>
        </div>

        <div class="file-actions">
          <button class="btn" @click="previewFile(f)">预览</button>
          <button class="btn solid" @click="downloadFile(f)">下载</button>
          <button v-if="isAdmin" class="btn danger" @click="openDelete(f)">删除</button>
        </div>
      </article>

      <div v-if="!files.length" class="empty">暂无资料文件</div>
    </div>

    <p class="hint">把文件放入 backend/data/files/ 即可自动出现在此列表，HTML / PDF 支持在线预览</p>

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
        <div class="del-actions">
          <button class="btn" @click="delDialog = false">取消</button>
          <button class="btn dangerous" :disabled="deleting" @click="confirmDelete">
            {{ deleting ? '删除中…' : '确认删除' }}
          </button>
        </div>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { getFiles, getSources, deleteFile } from '../api'
import { isAdmin } from '../composables/auth'
import { ElMessage } from 'element-plus'

const files = ref([])
const sourceCounts = ref({})
const delDialog = ref(false)
const delTarget = ref(null)
const delMode = ref('file')
const deleting = ref(false)

const delWordCount = computed(() =>
  delTarget.value ? sourceCounts.value[delTarget.value.name] || 0 : 0
)

const formatSize = (bytes) => {
  if (!bytes && bytes !== 0) return '—'
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`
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

const load = async () => {
  try {
    const { data } = await getFiles()
    files.value = data
  } catch {
    ElMessage.warning('资料文件加载失败')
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
    await load()
    loadSourceCounts()
  } catch {
    ElMessage.error('删除失败')
  } finally {
    deleting.value = false
  }
}

onMounted(() => {
  load()
  loadSourceCounts()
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
  margin-bottom: 22px;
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

.file-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.file-card {
  display: grid;
  grid-template-columns: 22px 46px 1fr auto;
  align-items: center;
  gap: 14px;
  background: var(--card);
  border: 1px solid var(--soft);
  border-radius: 14px;
  padding: 14px 16px;
  box-shadow: var(--shadow-soft);
  transition: 0.16s;
}

.file-card:hover {
  border-color: var(--edge);
  box-shadow: var(--shadow);
  transform: translateY(-1px);
}

.file-index {
  font-size: 11.5px;
  color: var(--muted);
  text-align: center;
  font-variant-numeric: tabular-nums;
}

.file-icon {
  width: 46px;
  height: 46px;
  border-radius: 12px;
  background: var(--accent-soft);
  color: var(--accent);
  font-size: 10.5px;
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
}

.btn {
  border: 1px solid var(--soft);
  background: transparent;
  color: var(--accent-2);
  border-radius: 999px;
  font-size: 12.5px;
  font-weight: 700;
  font-family: inherit;
  padding: 8px 18px;
  cursor: pointer;
  transition: 0.16s;
}

.btn:hover {
  border-color: var(--edge);
}

.btn.solid {
  background: var(--accent);
  border-color: var(--accent);
  color: #fff;
}

.btn.solid:hover {
  opacity: 0.92;
}

.btn.danger {
  border-color: rgba(201, 79, 79, 0.45);
  color: #c94f4f;
}

.btn.danger:hover {
  background: rgba(201, 79, 79, 0.08);
  border-color: #c94f4f;
}

.btn.dangerous {
  background: #c94f4f;
  border-color: #c94f4f;
  color: #fff;
}

.btn.dangerous:hover:not(:disabled) {
  opacity: 0.92;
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

.del-actions {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
}

.empty {
  text-align: center;
  color: var(--muted);
  font-size: 13.5px;
  padding: 40px 0;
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

  .file-actions .btn {
    padding: 7px 14px;
    font-size: 12.5px;
  }

  .del-actions {
    gap: 8px;
  }

  .del-actions .btn {
    flex: 1 1 0;
    justify-content: center;
    min-height: 38px;
  }

  .file-card {
    grid-template-columns: 46px 1fr;
    grid-template-areas:
      'icon info'
      'actions actions';
    row-gap: 10px;
  }

  .file-index {
    display: none;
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
    flex-wrap: wrap;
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
