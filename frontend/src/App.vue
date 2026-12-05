<script setup lang="ts">
import { RouterLink, RouterView, useRoute } from 'vue-router'
import { useI18n } from 'vue-i18n'

const { t } = useI18n()
const route = useRoute()

// `match` lists every path prefix that belongs to the tab, so nested routes
// (e.g. /programs/:id/edit, /exercises/:id/history) keep their tab highlighted.
const navItems = [
  { to: '/workout', label: 'today', icon: 'play', match: ['/workout'] },
  { to: '/programs', label: 'programs', icon: 'clipboard', match: ['/programs', '/exercises'] },
  { to: '/history', label: 'progress', icon: 'chart', match: ['/history', '/report'] },
  { to: '/settings', label: 'profile', icon: 'user', match: ['/settings'] },
] as const

function isActive(item: (typeof navItems)[number]): boolean {
  return item.match.some((m) => route.path === m || route.path.startsWith(m + '/'))
}
</script>

<template>
  <div class="min-h-screen bg-bg text-tx">
    <!-- Desktop navbar -->
    <nav class="hidden md:block bg-s1 border-b border-line">
      <div class="max-w-5xl mx-auto px-4">
        <div class="flex items-center justify-between h-14">
          <span class="text-lg font-bold text-tx">GymCoach</span>
          <div class="flex gap-1">
            <RouterLink
              v-for="item in navItems"
              :key="item.to"
              :to="item.to"
              class="px-3 py-2 rounded-lg text-sm font-medium text-mu hover:text-tx hover:bg-s2 transition-colors"
              :class="isActive(item) && '!text-tx !bg-s2'"
            >
              {{ t('nav.' + item.label) }}
            </RouterLink>
          </div>
        </div>
      </div>
    </nav>

    <!-- Main content -->
    <main class="max-w-5xl mx-auto px-4 py-6 pb-[calc(var(--tabbar-h)+1rem)] md:pb-6">
      <RouterView />
    </main>

    <!-- Mobile bottom tab bar -->
    <nav class="fixed bottom-0 left-0 right-0 md:hidden bg-s1 border-t border-line z-50 pb-[env(safe-area-inset-bottom)]">
      <div class="flex items-center justify-around h-16">
        <RouterLink
          v-for="item in navItems"
          :key="item.to"
          :to="item.to"
          class="flex flex-col items-center justify-center gap-0.5 flex-1 py-2 text-mu transition-colors"
          :class="isActive(item) && '!text-acct'"
        >
          <!-- Clipboard icon -->
          <svg v-if="item.icon === 'clipboard'" xmlns="http://www.w3.org/2000/svg" class="h-5 w-5" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2">
            <path stroke-linecap="round" stroke-linejoin="round" d="M9 5H7a2 2 0 00-2 2v12a2 2 0 002 2h10a2 2 0 002-2V7a2 2 0 00-2-2h-2M9 5a2 2 0 002 2h2a2 2 0 002-2M9 5a2 2 0 012-2h2a2 2 0 012 2" />
          </svg>
          <!-- Play icon -->
          <svg v-else-if="item.icon === 'play'" xmlns="http://www.w3.org/2000/svg" class="h-5 w-5" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2">
            <path stroke-linecap="round" stroke-linejoin="round" d="M14.752 11.168l-3.197-2.132A1 1 0 0010 9.87v4.263a1 1 0 001.555.832l3.197-2.132a1 1 0 000-1.664z" />
            <path stroke-linecap="round" stroke-linejoin="round" d="M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
          </svg>
          <!-- Chart icon -->
          <svg v-else-if="item.icon === 'chart'" xmlns="http://www.w3.org/2000/svg" class="h-5 w-5" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2">
            <path stroke-linecap="round" stroke-linejoin="round" d="M3 3v18h18M7 14l4-4 4 4 5-7" />
          </svg>
          <!-- User icon -->
          <svg v-else-if="item.icon === 'user'" xmlns="http://www.w3.org/2000/svg" class="h-5 w-5" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2">
            <path stroke-linecap="round" stroke-linejoin="round" d="M16 7a4 4 0 11-8 0 4 4 0 018 0zM4 21a8 8 0 0116 0" />
          </svg>
          <span class="text-xs font-medium">{{ t('nav.' + item.label) }}</span>
        </RouterLink>
      </div>
    </nav>
  </div>
</template>
