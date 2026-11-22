import { getGenerationTask } from '../api'

const TERMINAL = ['succeeded', 'failed', 'skipped', 'cancelled']
const watchers = new Map()
let visibilityBound = false

const isHidden = () => typeof document !== 'undefined' && document.hidden

function bindVisibility() {
  if (visibilityBound || typeof document === 'undefined') return
  visibilityBound = true
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) return
    watchers.forEach(watcher => {
      if (!watcher.stopped) tick(watcher.id)
    })
  })
}

function schedule(watcher) {
  const interval = watcher.count < 10 ? 1500 : watcher.count < 20 ? 3000 : 5000
  clearTimeout(watcher.timer)
  watcher.timer = setTimeout(() => tick(watcher.id), interval)
}

function settle(watcher, data, timedOut = false) {
  watcher.stopped = true
  clearTimeout(watcher.timer)
  watchers.delete(watcher.id)
  watcher.listeners.forEach(handlers => {
    if (timedOut) handlers.onTimeout?.(data)
    else handlers.onFinish?.(data)
  })
}

async function tick(id) {
  const watcher = watchers.get(id)
  if (!watcher || watcher.stopped) return
  if (isHidden()) {
    schedule(watcher)
    return
  }
  try {
    const { data } = await getGenerationTask(id)
    watcher.count += 1
    watcher.last = data
    watcher.listeners.forEach(handlers => handlers.onUpdate?.(data))
    if (TERMINAL.includes(data.status)) {
      settle(watcher, data)
      return
    }
  } catch {
    // Transient network errors: keep the same task and retry on the next tick.
    watcher.count += 1
  }
  if (Date.now() - watcher.startedAt > watcher.maxMs) {
    settle(watcher, watcher.last, true)
    return
  }
  schedule(watcher)
}

/**
 * Watch one generation task. Multiple components may watch the same id; they
 * share a single poller. Returns an unsubscribe function.
 */
export function watchGenerationTask(id, handlers = {}) {
  if (!id) return () => {}
  bindVisibility()
  const maxMs = handlers.maxMs || 5 * 60 * 1000
  let watcher = watchers.get(id)
  if (!watcher) {
    watcher = {
      id,
      count: 0,
      startedAt: Date.now(),
      maxMs,
      listeners: new Set(),
      timer: null,
      stopped: false,
      last: null
    }
    watchers.set(id, watcher)
    watcher.timer = setTimeout(() => tick(id), 200)
  } else {
    watcher.maxMs = Math.max(watcher.maxMs, maxMs)
  }
  watcher.listeners.add(handlers)

  return () => {
    watcher.listeners.delete(handlers)
    if (!watcher.listeners.size) stopGenerationWatch(id)
  }
}

export function stopGenerationWatch(id) {
  const watcher = watchers.get(id)
  if (!watcher) return
  clearTimeout(watcher.timer)
  watcher.stopped = true
  watcher.listeners.clear()
  watchers.delete(id)
}
