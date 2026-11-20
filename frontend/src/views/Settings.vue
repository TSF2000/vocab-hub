<template>
  <div class="page">
    <header class="head">
      <div>
        <div class="kicker">ADMIN · SETTINGS</div>
        <h1>系统设置</h1>
        <div class="muted">
          本地模型服务地址与模型名，仅管理员可见；保存后立即生效，无需重启服务
        </div>
      </div>
      <router-link to="/admin" class="btn ghost">返回词库管理</router-link>
    </header>

    <section class="panel">
      <div class="panel-head">
        <div>
          <h2>本地模型服务</h2>
          <div class="muted">
            OpenAI 兼容接口（LM Studio / Ollama）。模型服务可以在另一台机器上，地址必须能被本服务访问。
          </div>
        </div>
        <span class="badge" :class="statusClass">{{ statusText }}</span>
      </div>

      <div class="field">
        <label>服务地址</label>
        <el-input
          v-model="form.base_url"
          placeholder="http://192.168.1.20:1234/v1"
          :disabled="!settings.editable || saving"
          clearable
        />
        <div class="hint">
          只支持 http/https；粘贴完整端点会自动截到服务根地址。默认值：{{ settings.default_base_url }}
        </div>
      </div>

      <div class="field">
        <label>模型名称 <span class="optional">选填</span></label>
        <el-input
          v-model="form.model"
          placeholder="留空表示自动选择服务端第一个可用模型"
          :disabled="!settings.editable || saving"
          clearable
        />
      </div>

      <div class="meta">
        当前生效：{{ settings.base_url }}<template v-if="settings.model"> · {{ settings.model }}</template>
        · 来源：{{ sourceLabel }}
        <template v-if="settings.updated_at">
          · 最近修改 {{ settings.updated_at }}<template v-if="settings.updated_by_name">（{{ settings.updated_by_name }}）</template>
        </template>
      </div>
      <div v-if="!settings.editable" class="locked">{{ settings.lock_reason }}</div>

      <div class="actions">
        <button class="btn ghost" :disabled="testing || !settings.editable" @click="runTest(false)">
          {{ testing ? '测试中…' : '测试连接' }}
        </button>
        <button class="btn ghost" :disabled="testingDeep || !settings.editable" @click="runTest(true)">
          {{ testingDeep ? '调用中…' : '深度测试' }}
        </button>
        <button class="btn primary" :disabled="saving || !settings.editable" @click="save">
          {{ saving ? '保存中…' : '保存' }}
        </button>
        <button class="btn danger" :disabled="resetting || !settings.editable" @click="reset">
          {{ resetting ? '恢复中…' : '恢复默认' }}
        </button>
      </div>

      <div v-if="result" class="result" :class="result.ok ? 'ok' : 'bad'">
        <div class="result-title">
          {{ result.ok ? '连接成功' : '连接失败' }} · {{ result.latency_ms }} ms
        </div>
        <div v-if="result.error" class="result-line">{{ result.error }}</div>
        <div v-if="result.warning" class="result-line warn">{{ result.warning }}</div>
        <div v-if="result.models && result.models.length" class="result-line">
          可用模型：{{ result.models.join('、') }}
        </div>
        <div class="result-time">检测时间 {{ result.checked_at }}</div>
      </div>
    </section>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  getLocalLlmSettings,
  getLocalModelStatus,
  resetLocalLlmSettings,
  saveLocalLlmSettings,
  testLocalLlm
} from '../api'

const settings = ref({
  base_url: '',
  model: '',
  source: 'builtin',
  default_base_url: '',
  default_source: 'builtin',
  updated_at: '',
  updated_by_name: '',
  editable: true,
  lock_reason: ''
})
const form = reactive({ base_url: '', model: '' })
const available = ref(null)
const result = ref(null)
const testing = ref(false)
const testingDeep = ref(false)
const saving = ref(false)
const resetting = ref(false)

const sourceLabel = computed(() => {
  const map = { db: '管理员配置', env: '环境变量', builtin: '内置默认' }
  return map[settings.value.source] || settings.value.source
})

const statusText = computed(() => {
  if (available.value === null) return '未检测'
  return available.value ? '已连接' : '不可达'
})

const statusClass = computed(() => {
  if (available.value === null) return 'unknown'
  return available.value ? 'online' : 'offline'
})

const applySettings = (data) => {
  settings.value = { ...settings.value, ...data }
  form.base_url = data.base_url || ''
  form.model = data.model || ''
}

const loadSettings = async () => {
  try {
    const { data } = await getLocalLlmSettings()
    applySettings(data)
  } catch (e) {
    ElMessage.error(e?.response?.data?.detail || '读取配置失败')
  }
}

const refreshStatus = async () => {
  try {
    const { data } = await getLocalModelStatus()
    available.value = Boolean(data.available)
  } catch {
    available.value = false
  }
}

const runTest = async (deep) => {
  if (!form.base_url.trim()) {
    ElMessage.warning('请先填写服务地址')
    return
  }
  const flag = deep ? testingDeep : testing
  flag.value = true
  try {
    const { data } = await testLocalLlm({
      base_url: form.base_url,
      model: form.model,
      deep
    })
    result.value = data
    if (data.ok) {
      ElMessage.success(deep ? '模型调用成功' : '连接成功')
    } else {
      ElMessage.error(data.error || '连接失败')
    }
  } catch (e) {
    ElMessage.error(e?.response?.data?.detail || '测试失败')
  } finally {
    flag.value = false
  }
}

const save = async () => {
  if (!settings.value.editable) return
  if (!form.base_url.trim()) {
    ElMessage.warning('请先填写服务地址')
    return
  }
  saving.value = true
  try {
    let probe = null
    try {
      const { data } = await testLocalLlm({
        base_url: form.base_url,
        model: form.model,
        deep: false
      })
      probe = data
    } catch {
      probe = null
    }
    result.value = probe
    if (!probe || !probe.ok) {
      try {
        await ElMessageBox.confirm(
          '当前地址暂时无法连通，仍要保存吗？保存后本地模型相关功能可能不可用。',
          '连通性提示',
          { confirmButtonText: '仍然保存', cancelButtonText: '取消', type: 'warning' }
        )
      } catch {
        return
      }
    }
    const { data } = await saveLocalLlmSettings({
      base_url: form.base_url,
      model: form.model
    })
    applySettings(data)
    ElMessage.success('已保存，新地址立即生效')
    refreshStatus()
  } catch (e) {
    ElMessage.error(e?.response?.data?.detail || '保存失败')
  } finally {
    saving.value = false
  }
}

const reset = async () => {
  try {
    await ElMessageBox.confirm(
      `将删除管理员配置，恢复为默认地址（${settings.value.default_base_url}）。此操作会记入审计日志。`,
      '恢复默认',
      { confirmButtonText: '恢复默认', cancelButtonText: '取消', type: 'warning' }
    )
  } catch {
    return
  }
  resetting.value = true
  try {
    const { data } = await resetLocalLlmSettings()
    applySettings(data)
    if (data.test) result.value = data.test
    if (data.test && !data.test.ok) {
      ElMessage.warning('已恢复默认，但默认地址当前不可达')
    } else {
      ElMessage.success('已恢复默认')
    }
    refreshStatus()
  } catch (e) {
    ElMessage.error(e?.response?.data?.detail || '恢复默认失败')
  } finally {
    resetting.value = false
  }
}

onMounted(async () => {
  await loadSettings()
  refreshStatus()
})
</script>

<style scoped>
.page {
  max-width: 880px;
  margin: 0 auto;
  padding: 32px 18px 80px;
}

.head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 20px;
  margin-bottom: 18px;
}

.kicker {
  font-size: 11px;
  letter-spacing: 0.22em;
  color: var(--accent);
  font-weight: 700;
}

h1 {
  margin: 8px 0 6px;
  font-size: 26px;
  letter-spacing: -0.02em;
  color: var(--ink);
}

h2 {
  margin: 0 0 4px;
  font-size: 17px;
  color: var(--ink);
}

.muted {
  color: var(--muted);
  font-size: 12.5px;
  line-height: 1.6;
}

.panel {
  padding: 22px;
  background: var(--card);
  border: 1px solid var(--soft);
  border-radius: 14px;
  box-shadow: var(--shadow-soft);
}

.panel-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  padding-bottom: 16px;
  border-bottom: 1px solid var(--soft);
  margin-bottom: 18px;
}

.badge {
  flex: 0 0 auto;
  padding: 4px 12px;
  border-radius: 999px;
  font-size: 11.5px;
  font-weight: 700;
}

.badge.online {
  background: rgba(46, 160, 67, 0.12);
  color: #2ea043;
}

.badge.offline {
  background: var(--accent-soft);
  color: var(--accent);
}

.badge.unknown {
  background: var(--hover);
  color: var(--muted);
}

.field {
  margin-bottom: 18px;
}

.field > label {
  display: block;
  margin-bottom: 7px;
  font-size: 12.5px;
  font-weight: 700;
  color: var(--ink);
}

.optional {
  margin-left: 4px;
  color: var(--muted);
  font-weight: 500;
}

.hint {
  margin-top: 6px;
  color: var(--muted);
  font-size: 11.5px;
  line-height: 1.6;
}

.meta {
  padding: 10px 12px;
  border-radius: 10px;
  background: var(--hover);
  color: var(--muted);
  font-size: 12px;
  line-height: 1.7;
  word-break: break-all;
}

.locked {
  margin-top: 10px;
  padding: 10px 12px;
  border-radius: 10px;
  background: var(--accent-soft);
  color: var(--accent);
  font-size: 12px;
  font-weight: 600;
}

.actions {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: 18px;
}

.btn {
  border: 1px solid var(--soft);
  background: transparent;
  color: var(--ink);
  border-radius: 999px;
  font-size: 13px;
  font-weight: 700;
  font-family: inherit;
  padding: 10px 22px;
  cursor: pointer;
  transition: 0.16s;
  text-decoration: none;
  white-space: nowrap;
}

.btn:hover {
  border-color: var(--accent);
  color: var(--accent);
}

.btn.primary {
  background: var(--accent);
  border-color: var(--accent);
  color: #fff;
}

.btn.primary:hover {
  opacity: 0.92;
  color: #fff;
}

.btn.danger {
  color: #c0392b;
}

.btn.danger:hover {
  border-color: #c0392b;
  color: #c0392b;
}

.btn:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.result {
  margin-top: 18px;
  padding: 14px;
  border-radius: 12px;
  border: 1px solid var(--soft);
  font-size: 12.5px;
}

.result.ok {
  background: rgba(46, 160, 67, 0.06);
  border-color: rgba(46, 160, 67, 0.25);
}

.result.bad {
  background: var(--accent-soft);
  border-color: var(--accent);
}

.result-title {
  font-weight: 700;
  color: var(--ink);
  margin-bottom: 6px;
}

.result-line {
  color: var(--ink);
  line-height: 1.7;
  word-break: break-all;
}

.result-line.warn {
  color: #b7791f;
}

.result-time {
  margin-top: 6px;
  color: var(--muted);
  font-size: 11px;
}
</style>
