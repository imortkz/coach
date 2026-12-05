<script setup lang="ts">
import { RouterLink } from 'vue-router'
import { useI18n } from 'vue-i18n'

type Section = 'programs' | 'progress'

defineProps<{ section: Section }>()

const { t } = useI18n()

const SECTIONS = {
  programs: [
    { to: '/programs', label: 'nav.programs' },
    { to: '/exercises', label: 'nav.exercises' },
  ],
  progress: [
    { to: '/history', label: 'nav.history' },
    { to: '/report', label: 'nav.report' },
  ],
} as const
</script>

<template>
  <div class="flex gap-1 bg-s2 rounded-xl p-1 mb-5" role="tablist">
    <RouterLink
      v-for="item in SECTIONS[section]"
      :key="item.to"
      :to="item.to"
      role="tab"
      class="flex-1 text-center px-3 py-1.5 text-sm font-medium rounded-lg text-mu transition-colors"
      active-class="!bg-s1 !text-tx shadow-sm"
    >
      {{ t(item.label) }}
    </RouterLink>
  </div>
</template>
