<script setup lang="ts">
import { useI18n } from 'vue-i18n'

const { t } = useI18n()

defineProps<{
  prevLabel: string | null
  nextLabel: string | null
}>()

const emit = defineEmits<{ prev: []; next: []; all: [] }>()
</script>

<template>
  <div class="mt-2 grid grid-cols-[1fr_auto_1fr] items-center gap-2 text-xs text-mu">
    <button
      type="button"
      data-testid="nav-prev"
      :disabled="prevLabel === null"
      class="min-h-[44px] text-left truncate disabled:opacity-30"
      @click="emit('prev')"
    >
      ‹ {{ prevLabel ?? t('workout.prev_block') }}
    </button>
    <button
      type="button"
      data-testid="nav-all"
      class="min-h-[44px] px-2 font-medium text-tx"
      @click="emit('all')"
    >
      {{ t('workout.all_exercises') }}
    </button>
    <button
      type="button"
      data-testid="nav-next"
      :disabled="nextLabel === null"
      class="min-h-[44px] text-right truncate disabled:opacity-30"
      @click="emit('next')"
    >
      {{ nextLabel ?? t('workout.next_block') }} ›
    </button>
  </div>
</template>
