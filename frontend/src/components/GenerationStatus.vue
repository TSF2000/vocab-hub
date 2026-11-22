<template>
  <span v-if="status && status !== 'succeeded'" class="gen" :class="tone">
    <i v-if="isBusy" class="spin"></i>
    <span class="label">{{ label }}</span>
    <span v-if="sub" class="sub">{{ sub }}</span>
    <button
      v-if="showRetry"
      type="button"
      class="retry"
      :disabled="retryBusy"
      @click.stop="$emit('retry')"
    >{{ retryBusy ? '重试中…' : '重试' }}</button>
    <router-link v-if="unconfigured" to="/admin/settings" class="link" @click.stop>去设置</router-link>
  </span>
  <span v-else-if="status === 'succeeded' && result?.failed" class="gen success">
    <span class="label">已完成</span>
    <span class="sub">成功 {{ result.succeeded || 0 }}，失败 {{ result.failed }}</span>
  </span>
</template>

<script setup>
import { computed } from 'vue'

const props = defineProps({
  status: { type: String, default: '' },
  errorCode: { type: String, default: '' },
  errorMessage: { type: String, default: '' },
  queuePosition: { type: Number, default: 0 },
  progress: { type: Object, default: null },
  result: { type: Object, default: null },
  typeLabel: { type: String, default: '' },
  retryable: { type: Boolean, default: true },
  retryBusy: { type: Boolean, default: false }
})

defineEmits(['retry'])

const isBusy = computed(() => ['pending', 'running'].includes(props.status))
const unconfigured = computed(() => props.errorCode === 'model_unconfigured')

const tone = computed(() => {
  if (isBusy.value) return 'busy'
  if (props.status === 'succeeded') return 'success'
  if (unconfigured.value) return 'muted'
  if (props.status === 'cancelled') return 'muted'
  return 'danger'
})

const label = computed(() => {
  if (props.status === 'pending') return '排队中'
  if (props.status === 'running') return `${props.typeLabel || '内容'}生成中…`
  if (props.status === 'succeeded') return '已完成'
  if (props.status === 'cancelled') return '已取消'
  if (props.status === 'skipped') {
    return unconfigured.value ? '未配置本地模型' : (props.errorMessage || '已跳过')
  }
  return props.errorMessage || '生成失败'
})

const sub = computed(() => {
  if (props.status === 'pending' && props.queuePosition > 1) {
    return `前方 ${props.queuePosition - 1} 个`
  }
  if (props.progress && props.progress.total) {
    return `已处理 ${props.progress.done || 0} / ${props.progress.total}`
  }
  return ''
})

const showRetry = computed(
  () => !isBusy.value && props.status !== 'succeeded' && props.retryable && !unconfigured.value
)
</script>

<style scoped>
.gen {
  display: inline-flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 5px;
  font-size: 11.5px;
  line-height: 1.5;
  color: var(--muted);
}

.gen.busy {
  color: var(--accent-2);
}

.gen.success {
  color: #3fa46a;
}

.gen.danger {
  color: #c45656;
}

.gen.muted {
  color: var(--muted);
}

.label {
  font-weight: 600;
}

.sub {
  color: var(--muted);
}

.spin {
  width: 10px;
  height: 10px;
  border: 1.5px solid currentColor;
  border-right-color: transparent;
  border-radius: 50%;
  animation: gen-spin 0.7s linear infinite;
}

@keyframes gen-spin {
  to {
    transform: rotate(360deg);
  }
}

.retry,
.link {
  border: 1px solid var(--soft);
  border-radius: 999px;
  padding: 1px 8px;
  font-size: 11px;
  font-family: inherit;
  color: var(--accent-2);
  background: var(--card);
  cursor: pointer;
  text-decoration: none;
  transition: 0.14s;
}

.retry:hover,
.link:hover {
  border-color: var(--accent);
  color: var(--accent);
  background: var(--accent-soft);
}

.retry:disabled {
  opacity: 0.6;
  cursor: default;
}
</style>
