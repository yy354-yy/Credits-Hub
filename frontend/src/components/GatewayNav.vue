<script setup lang="ts">
import { useSessionStore } from '@/stores/session'

const session = useSessionStore()
</script>

<template>
  <nav class="ui-subnav" aria-label="网关子页">
    <RouterLink class="ui-subnav__link" exact-active-class="is-active" to="/gateway">概览</RouterLink>
    <RouterLink class="ui-subnav__link" exact-active-class="is-active" to="/gateway/logs">调用记录</RouterLink>
    <RouterLink class="ui-subnav__link" exact-active-class="is-active" to="/gateway/stats">调用统计</RouterLink>
    <RouterLink class="ui-subnav__link" exact-active-class="is-active" to="/gateway/guide">接入指南</RouterLink>
    <RouterLink v-if="session.isAdmin" class="ui-subnav__link" exact-active-class="is-active" to="/gateway/zm-stats">ZM 统计</RouterLink>
  </nav>
</template>

<style scoped>
@media (max-width: 520px) {
  .ui-subnav { flex-wrap: wrap; }
  .ui-subnav .ui-subnav__link { flex: 1 0 auto; justify-content: center; padding-inline: 7px; min-height: 36px; }
}
</style>
