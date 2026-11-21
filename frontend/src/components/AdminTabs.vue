<template>
  <nav class="admin-tabs">
    <router-link to="/admin" class="tab" :class="{ active: $route.path === '/admin' }">词库</router-link>
    <router-link to="/admin/accounts" class="tab" :class="{ active: $route.path === '/admin/accounts' }">账号</router-link>
    <router-link to="/admin/settings" class="tab" :class="{ active: $route.path === '/admin/settings' }">系统设置</router-link>
  </nav>
</template>

<style scoped>
.admin-tabs {
  display: inline-flex;
  gap: 4px;
  padding: 3px;
  margin-bottom: 18px;
  border: 1px solid var(--soft);
  border-radius: 999px;
  background: var(--card);
}

.tab {
  padding: 6px 16px;
  border-radius: 999px;
  color: var(--muted);
  font-size: 12.5px;
  font-weight: 600;
  text-decoration: none;
  transition: 0.16s;
}

.tab:hover {
  color: var(--ink);
  background: var(--hover);
}

.tab.active {
  background: var(--accent-soft);
  color: var(--accent);
}
</style>
