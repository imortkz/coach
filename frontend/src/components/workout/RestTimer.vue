<script setup lang="ts">
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import type { RestNext } from './restNext'
import { useCoachStore } from '@/stores/coach'
import CoachSlot from './CoachSlot.vue'
import CoachCard from './CoachCard.vue'

const props = defineProps<{
  remaining: number
  totalSeconds: number
  // "k/n" for a superset round, null for a single exercise.
  round?: { n: number; total: number } | null
  next?: RestNext | null
}>()

const emit = defineEmits<{
  skip: []
  adjust: [deltaSeconds: number]
}>()

const { t } = useI18n()
const coach = useCoachStore()

const RADIUS = 45
const CIRCUMFERENCE = 2 * Math.PI * RADIUS

function format(seconds: number): string {
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`
}

const timeDisplay = computed(() => format(props.remaining))
const totalDisplay = computed(() => format(props.totalSeconds))

const dashOffset = computed(() => {
  const fraction = props.totalSeconds > 0 ? Math.min(props.remaining / props.totalSeconds, 1) : 0
  return CIRCUMFERENCE * (1 - fraction)
})
</script>

<template>
  <div data-testid="rest-screen" data-no-swipe class="flex-1 flex flex-col items-center pt-6">
    <div class="relative w-56 h-56">
      <svg viewBox="0 0 100 100" class="w-full h-full -rotate-90" aria-hidden="true">
        <circle cx="50" cy="50" :r="RADIUS" stroke-width="6" fill="none" class="stroke-s3" />
        <circle
          data-testid="rest-ring"
          cx="50"
          cy="50"
          :r="RADIUS"
          stroke-width="6"
          fill="none"
          stroke-linecap="round"
          class="stroke-acc transition-[stroke-dashoffset] duration-1000 ease-linear"
          :stroke-dasharray="CIRCUMFERENCE"
          :stroke-dashoffset="dashOffset"
        />
      </svg>
      <div class="absolute inset-0 flex flex-col items-center justify-center">
        <div data-testid="rest-label" class="text-[11px] text-mu uppercase tracking-widest">
          {{ round ? t('workout.rest_round', { n: round.n, total: round.total }) : t('workout.rest') }}
        </div>
        <div data-testid="rest-remaining" class="text-6xl font-bold tabular-nums text-tx">{{ timeDisplay }}</div>
        <div class="text-xs text-mu mt-1 tabular-nums">{{ t('workout.rest_of', { total: totalDisplay }) }}</div>
      </div>
    </div>

    <div class="flex gap-3 mt-5 text-sm">
      <button
        type="button"
        data-testid="rest-minus"
        class="h-11 px-4 rounded-full bg-s2 text-tx"
        @click="emit('adjust', -15)"
      >
        {{ t('workout.rest_minus') }}
      </button>
      <button
        type="button"
        data-testid="rest-plus"
        class="h-11 px-4 rounded-full bg-s2 text-tx"
        @click="emit('adjust', 30)"
      >
        {{ t('workout.rest_plus') }}
      </button>
      <button
        type="button"
        data-testid="rest-skip"
        class="h-11 px-4 rounded-full bg-s2 text-acct"
        @click="emit('skip')"
      >
        {{ t('workout.rest_skip') }}
      </button>
    </div>

    <!-- What is next -->
    <div
      v-if="next && next.items.length > 1"
      data-testid="rest-next"
      class="mt-5 w-full rounded-2xl bg-s1 border border-line px-4 py-3 text-sm"
    >
      <div class="text-[11px] text-mu uppercase mb-1.5">
        {{ t('workout.rest_next_head', { title: next.title, position: next.position }) }}
      </div>
      <div
        v-for="item in next.items"
        :key="item.letter ?? item.name"
        class="flex justify-between gap-3 mt-1 first:mt-0"
      >
        <span class="min-w-0 truncate"><b v-if="item.letter">{{ item.letter }}</b> {{ item.name }}</span>
        <span class="shrink-0 tabular-nums font-semibold text-tx">{{ item.value }}</span>
      </div>
    </div>
    <div v-else-if="next" data-testid="rest-next" class="mt-5 text-sm text-mu text-center">
      {{ t('workout.rest_next') }}
      <span class="text-tx font-semibold">{{ next.items[0].name }} · {{ next.position }} · {{ next.items[0].value }}</span>
    </div>

    <div class="mt-auto w-full pt-6">
      <CoachSlot v-if="coach.showRestCard">
        <CoachCard variant="rest" />
      </CoachSlot>
    </div>
  </div>
</template>
