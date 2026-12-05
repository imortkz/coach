<script setup lang="ts">
import { onMounted, computed, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useProgramsStore } from '@/stores/programs'
import { useRecentWorkoutsStore } from '@/stores/recent'
import { useCoachStore } from '@/stores/coach'
import { useDisplayName } from '@/composables/useDisplayName'
import { daysSinceLast, lastDoneAt, nextProgram, volumeChange4w, workoutsThisWeek } from '@/lib/workoutStats'
import CoachSlot from './CoachSlot.vue'
import type { Program } from '@/types'

const { t, locale } = useI18n()
const { displayName } = useDisplayName()

const emit = defineEmits<{
  select: [programId: string]
}>()

const store = useProgramsStore()
const recent = useRecentWorkoutsStore()
const coach = useCoachStore()

onMounted(() => {
  store.fetchPrograms()
  recent.load()
})

const programs = computed(() => store.programs)
const loading = computed(() => store.loading)

const now = new Date()
const MAX_CHIPS = 3

const dateText = computed(() =>
  now.toLocaleDateString(locale.value, { weekday: 'long', day: 'numeric', month: 'long' }),
)
const greeting = computed(() => {
  const h = now.getHours()
  if (h < 5 || h >= 18) return t('today.greeting_evening')
  return h < 12 ? t('today.greeting_morning') : t('today.greeting_day')
})

const next = computed(() => nextProgram(programs.value, recent.workouts))
// The coach's note about the next workout; empty (and never requested) when the coach is off.
watch(() => next.value?.id, (id) => { if (id) void coach.loadPreWorkout(id) }, { immediate: true })
const preNote = computed(() => (next.value && coach.active ? coach.preWorkout[next.value.id] ?? null : null))

const others = computed(() => programs.value.filter((p) => p.id !== next.value?.id))

const chips = computed(() =>
  (next.value?.exercises ?? [])
    .map((pe) => (pe.exercise ? displayName(pe.exercise) : ''))
    .filter(Boolean),
)
const supersetCount = computed(
  () => new Set((next.value?.exercises ?? []).map((pe) => pe.superset_group).filter(Boolean)).size,
)

const weekCount = computed(() => workoutsThisWeek(recent.workouts, now))
const daysSince = computed(() => daysSinceLast(recent.workouts, now))
const volumeDelta = computed(() => volumeChange4w(recent.workouts, now))
const volumeText = computed(() => {
  const d = volumeDelta.value
  return d === null ? '—' : `${d > 0 ? '+' : ''}${d}%`
})
const volumeClass = computed(() => {
  const d = volumeDelta.value
  if (d === null || d === 0) return 'text-tx'
  return d > 0 ? 'text-ok' : 'text-warn'
})

function lastDoneText(program: Program): string {
  const at = lastDoneAt(program.id, recent.workouts)
  if (!at) return t('today.never_done')
  return t('today.last_done', { date: at.toLocaleDateString(locale.value, { day: 'numeric', month: 'short' }) })
}
</script>

<template>
  <div class="max-w-md mx-auto" data-testid="today">
    <div class="text-mu text-sm first-letter:uppercase">{{ dateText }}</div>
    <h1 class="text-2xl font-bold text-tx mt-0.5">{{ greeting }}</h1>

    <div v-if="loading || !recent.loaded" class="text-center py-12 text-mu">
      {{ t('workout.loading_programs') }}
    </div>

    <div v-else-if="programs.length === 0" class="text-center py-12">
      <p class="text-mu mb-4">{{ t('workout.no_programs') }}</p>
      <router-link to="/programs/new" class="text-acct hover:text-tx font-medium">
        {{ t('workout.create_program_link') }}
      </router-link>
    </div>

    <template v-else-if="next">
      <div class="mt-4 rounded-3xl bg-acc text-black p-5" data-testid="next-program">
        <div class="text-xs font-semibold uppercase tracking-wider opacity-70">{{ t('today.next_label') }}</div>
        <div class="text-3xl font-extrabold mt-1 break-words">{{ next.name }}</div>
        <div class="text-sm mt-1 opacity-80">
          {{ t('today.exercises', next.exercises.length) }}
          <template v-if="supersetCount > 0"> · {{ t('today.supersets', supersetCount) }}</template>
        </div>
        <div v-if="chips.length" class="flex gap-1.5 mt-3 flex-wrap">
          <span
            v-for="name in chips.slice(0, MAX_CHIPS)"
            :key="name"
            class="text-[11px] px-2 py-0.5 rounded-full bg-black/10"
          >{{ name }}</span>
          <span v-if="chips.length > MAX_CHIPS" class="text-[11px] px-2 py-0.5 rounded-full bg-black/10">
            {{ t('today.more_chips', { n: chips.length - MAX_CHIPS }) }}
          </span>
        </div>
        <button
          type="button"
          data-testid="start-next"
          class="mt-4 w-full h-12 rounded-2xl bg-black text-acc font-bold text-base active:opacity-80"
          @click="emit('select', next.id)"
        >
          ▶ {{ t('today.start') }}
        </button>
      </div>

      <CoachSlot v-if="preNote" class="mt-3">
        <div data-testid="coach-pre-workout" class="rounded-2xl bg-s1 border border-coach/40 px-4 py-3">
          <div class="flex items-center gap-2 text-coacht text-xs font-semibold">
            <span class="w-5 h-5 rounded-full bg-coach/20 flex items-center justify-center text-[10px]">AI</span>
            {{ t('coach.pre_label') }}
          </div>
          <p class="mt-2 text-[13.5px] leading-snug text-tx">{{ preNote.text }}</p>
        </div>
      </CoachSlot>

      <div class="mt-3 grid grid-cols-3 gap-2" data-testid="today-metrics">
        <div class="rounded-2xl bg-s1 border border-line p-3">
          <div class="text-xl font-bold text-tx">{{ weekCount }}</div>
          <div class="text-[11px] text-mu">{{ t('today.week_workouts') }}</div>
        </div>
        <div class="rounded-2xl bg-s1 border border-line p-3">
          <div class="text-xl font-bold text-tx">{{ daysSince ?? '—' }}</div>
          <div class="text-[11px] text-mu">{{ t('today.days_since') }}</div>
        </div>
        <div class="rounded-2xl bg-s1 border border-line p-3">
          <div class="text-xl font-bold" :class="volumeClass">{{ volumeText }}</div>
          <div class="text-[11px] text-mu">{{ t('today.volume_4w') }}</div>
        </div>
      </div>

      <template v-if="others.length > 0">
        <div class="mt-4 text-xs text-mu">{{ t('today.other_programs') }}</div>
        <div class="mt-2 grid grid-cols-2 gap-2">
          <button
            v-for="program in others"
            :key="program.id"
            type="button"
            data-testid="other-program"
            class="text-left rounded-2xl bg-s1 border border-line p-3 hover:border-acc transition-colors active:bg-acc/10"
            @click="emit('select', program.id)"
          >
            <div class="font-semibold text-sm text-tx truncate">{{ program.name }}</div>
            <div class="text-[11px] text-mu">
              {{ t('today.exercises', program.exercises.length) }} · {{ lastDoneText(program) }}
            </div>
          </button>
        </div>
      </template>
    </template>
  </div>
</template>
