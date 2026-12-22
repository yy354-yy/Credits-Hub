<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import AppSidebar from './AppSidebar.vue'
import AppTopbar from './AppTopbar.vue'
import CommandPalette from './CommandPalette.vue'
import AnnouncementBanner from './AnnouncementBanner.vue'
import { useUiStore } from '@/stores/ui'
import { useSettingsStore } from '@/stores/settings'
import { usePlatformsStore } from '@/stores/platforms'
import { appScrollEl } from '@/utils/appScroll'

const ui = useUiStore()
const settings = useSettingsStore()
const platforms = usePlatformsStore()
const route = useRoute()
const scrollRef = ref<HTMLElement | null>(null)

function onGlobalKeydown(event: KeyboardEvent) {
  const target = event.target as HTMLElement | null
  const typing =
    target instanceof HTMLElement &&
    (target.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName))

  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
    event.preventDefault()
    ui.toggleCommand()
    return
  }

  if (event.key === 'Escape') {
    if (ui.commandOpen) {
      event.preventDefault()
      ui.closeCommand()
      return
    }
    if (ui.mobileNavOpen) {
      event.preventDefault()
      ui.mobileNavOpen = false
      return
    }
    if (typing) return
    return
  }
}

const mobileViewport = window.matchMedia('(max-width: 767px)')
function syncDrawer() {
  if (!mobileViewport.matches) ui.mobileNavOpen = false
}

onMounted(() => {
  syncDrawer()
  mobileViewport.addEventListener('change', syncDrawer)
  appScrollEl.value = scrollRef.value
  void settings.load()
  void platforms.load()
  window.addEventListener('keydown', onGlobalKeydown)
})

onBeforeUnmount(() => {
  mobileViewport.removeEventListener('change', syncDrawer)
  window.removeEventListener('keydown', onGlobalKeydown)
})

// 新页面从顶部开始；列表页会在数据就绪后自行恢复返回位置。
watch(
  () => route.fullPath,
  () => {
    ui.closeCommand()
    if (scrollRef.value) scrollRef.value.scrollTop = 0
  },
)
</script>

<template>
  <a class="skip-link" href="#main">跳到主内容</a>
  <div class="app-shell" :class="{ 'is-collapsed': ui.sidebarCollapsed }">
    <AppSidebar />
    <div
      v-if="ui.mobileNavOpen"
      class="app-shell__scrim"
      aria-hidden="true"
      @click="ui.mobileNavOpen = false"
    ></div>
    <div class="app-main">
      <AppTopbar />
      <main id="main" ref="scrollRef" class="app-scroll" tabindex="-1">
        <div class="app-canvas">
          <AnnouncementBanner />
          <slot />
        </div>
      </main>
    </div>
  </div>
  <CommandPalette />
</template>

<style scoped>
.app-shell {
  display: grid;
  grid-template-columns: var(--sidebar-width) minmax(0, 1fr);
  height: 100dvh;
  overflow: hidden;
  background: var(--bg);
}

.app-shell.is-collapsed {
  --sidebar-width: var(--sidebar-collapsed-width);
}

.app-main {
  display: grid;
  grid-template-rows: var(--topbar-h) minmax(0, 1fr);
  min-width: 0;
  min-height: 0;
}

.app-scroll {
  min-width: 0;
  min-height: 0;
  overflow: auto;
  padding: 24px 28px 36px;
  scrollbar-gutter: stable;
}

.app-scroll:focus {
  outline: none;
}

.app-canvas {
  width: 100%;
  max-width: 1400px;
  margin-inline: auto;
  min-width: 0;
}

.app-shell__scrim {
  display: none;
}

.skip-link {
  position: absolute;
  left: 12px;
  top: -48px;
  z-index: 130;
  padding: 8px 12px;
  border-radius: var(--radius-sm);
  background: var(--accent-soft);
  color: var(--accent);
  font-size: 13px;
  transition: top var(--motion-fast) var(--motion-ease);
}

.skip-link:focus {
  top: 12px;
}

@media (max-width: 1023px) {
  .app-scroll {
    padding: 20px 20px 30px;
  }
}

@media (max-width: 767px) {
  .app-shell {
    grid-template-columns: minmax(0, 1fr);
  }

  .app-main {
    grid-template-rows: 56px minmax(0, 1fr);
  }

  .app-scroll {
    padding: 16px 14px 28px;
  }

  .app-shell__scrim {
    display: block;
    position: fixed;
    inset: 0;
    z-index: 55;
    background: var(--overlay);
    animation: fade-in var(--motion-fast) var(--motion-ease);
  }
}

@keyframes fade-in {
  from {
    opacity: 0;
  }
  to {
    opacity: 1;
  }
}
</style>
