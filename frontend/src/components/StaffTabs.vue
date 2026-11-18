<template>
  <nav class="staff-tabs">
    <router-link to="/teacher" class="tab" :class="{ active: $route.path === '/teacher' }">学生</router-link>
    <router-link to="/teacher/schedule" class="tab" :class="{ active: $route.path === '/teacher/schedule' }">排课</router-link>
    <router-link to="/teacher/audit" class="tab" :class="{ active: $route.path === '/teacher/audit' }">审计</router-link>
  </nav>
</template>

<style scoped>
.staff-tabs {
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
