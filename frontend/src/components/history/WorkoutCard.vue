<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { useExercisesStore } from '@/stores/exercises'
import { useCoachStore } from '@/stores/coach'
import { useDisplayName } from '@/composables/useDisplayName'
import { workingVolume } from '@/lib/workoutStats'
import type { CoachReview, Workout } from '@/types'

const props = defineProps<{
  workout: Workout
  expanded: boolean
  programName: string
}>()

const emit = defineEmits<{
  toggle: []
  delete: []
  'view-version': [programId: string, version: number]
}>()

const { t } = useI18n()
const exercisesStore = useExercisesStore()
const coach = useCoachStore()

// The review is fetched the first time the card is opened (404 = there is none).
const review = ref<CoachReview | null>(null)
watch(
  () => props.expanded,
  async (open) => {
    if (open && props.workout.completed_at && !review.value) review.value = await coach.fetchReview(props.workout.id)
  },
  { immediate: true },
)
// The badge comes from the server's `has_review` (older responses lack it: then only a review
// seen this session counts). A coach known to be off shows no badge.
const hasReview = computed(
  () => review.value !== null || coach.hasReview(props.workout.id) || (props.workout.has_review === true && coach.enabled !== false),
)
const BULLET_MARKS = { good: { mark: '↑', cls: 'text-ok' }, warn: { mark: '!', cls: 'text-warn' }, next: { mark: '→', cls: 'text-coacht' } } as const
const { displayName } = useDisplayName()

// Compute display fields from workout data
const exerciseCount = computed(() => {
  const ids = new Set(props.workout.sets.map((s) => s.exercise_id))
  return ids.size
})

const totalSets = computed(() => {
  return props.workout.sets.filter((s) => !s.is_warmup).length
})

const volumeDisplay = computed(() => {
  const vol = workingVolume(props.workout.sets)
  if (vol <= 0) return null
  return vol >= 1000 ? `${(vol / 1000).toFixed(1)} ${t('summary.tons')}` : `${Math.round(vol)} ${t('summary.kg')}`
})

const durationDisplay = computed(() => {
  if (!props.workout.started_at || !props.workout.completed_at) return null
  const startRaw = props.workout.started_at
  const start = new Date(startRaw.endsWith('Z') ? startRaw : startRaw + 'Z')
  const endRaw = props.workout.completed_at!
  const end = new Date(endRaw.endsWith('Z') ? endRaw : endRaw + 'Z')
  const diffMs = end.getTime() - start.getTime()
  if (diffMs < 0) return null
  const totalMinutes = Math.round(diffMs / 60000)
  if (totalMinutes >= 60) {
    const hours = Math.floor(totalMinutes / 60)
    const mins = totalMinutes % 60
    return `${hours}${t('summary.hours_short')} ${mins}${t('summary.mins_short')}`
  }
  return `${totalMinutes}${t('summary.mins_short')}`
})

const formattedDate = computed(() => {
  const d = new Date(props.workout.completed_at || props.workout.started_at)
  return d.toLocaleDateString(undefined, {
    weekday: 'short',
    month: 'short',
    day: 'numeric',
  })
})

// Group sets by exercise for expanded view
interface ExerciseGroup {
  exerciseId: string
  displayName: string
  sets: { set_number: number; weight_kg: number | null; reps: number | null; is_warmup: boolean }[]
}

interface HistoryBlock {
  key: string
  supersetGroup: string | null
  exercises: ExerciseGroup[]
}

const historyBlocks = computed<HistoryBlock[]>(() => {
  const blocks = new Map<string, HistoryBlock>()
  for (const s of props.workout.sets) {
    const exId = String(s.exercise_id)
    const blockKey = s.superset_group ? `superset:${s.superset_group}` : `exercise:${exId}`
    if (!blocks.has(blockKey)) {
      blocks.set(blockKey, {
        key: blockKey,
        supersetGroup: s.superset_group ?? null,
        exercises: [],
      })
    }
    const block = blocks.get(blockKey)!
    let group = block.exercises.find((candidate) => candidate.exerciseId === exId)
    if (!group) {
      const exercise = exercisesStore.exercises.find((e) => e.id === exId)
      const name = exercise
        ? displayName(exercise)
        : (s.exercise?.name || `Exercise #${exId}`)
      group = {
        exerciseId: exId,
        displayName: name,
        sets: [],
      }
      block.exercises.push(group)
    }
    group.sets.push({
      set_number: s.set_number,
      weight_kg: s.weight_kg,
      reps: s.reps,
      is_warmup: s.is_warmup,
    })
  }
  return Array.from(blocks.values())
})

function formatWeight(weight_kg: number | null, reps: number | null): string {
  const w = weight_kg !== null ? `${weight_kg}${t('summary.kg')}` : t('history.bodyweight')
  const r = reps !== null ? `${reps} ${t('history.reps_short')}` : '-'
  return `${w} x ${r}`
}

function onVersionBadgeClick() {
  if (props.workout.program_id === null || props.workout.program_version === null) return
  emit('view-version', props.workout.program_id, props.workout.program_version)
}
</script>

<template>
  <div class="bg-s1 rounded-lg border border-line shadow-sm overflow-hidden">
    <!-- Card header (always visible) -->
    <div class="flex items-stretch">
    <div
      role="button"
      tabindex="0"
      class="flex-1 min-w-0 flex items-center justify-between px-4 py-3 hover:bg-s2 transition-colors text-left cursor-pointer"
      @click="emit('toggle')"
      @keydown.enter.space.prevent="emit('toggle')"
    >
      <div class="flex flex-col gap-0.5 min-w-0">
        <div class="flex items-center gap-2">
          <span class="text-sm font-semibold text-tx">{{ formattedDate }}</span>
          <span v-if="programName" class="text-xs text-mu truncate">{{ programName }}</span>
          <button
            v-if="workout.program_id !== null && workout.program_version !== null"
            data-testid="version-badge"
            class="text-[10px] font-medium text-acct bg-acc/15 rounded-full px-1.5 py-0.5 hover:bg-acc/20 transition-colors shrink-0"
            :title="t('history.version_view_title', { n: workout.program_version })"
            @click.stop="onVersionBadgeClick"
          >
            {{ t('history.version_badge', { n: workout.program_version }) }}
          </button>
        </div>
        <div class="flex items-center gap-3 text-xs text-mu">
          <span
            v-if="hasReview"
            data-testid="review-badge"
            class="text-[10px] font-medium text-coacht bg-coach/15 rounded-full px-1.5 py-0.5"
          >{{ t('coach.review_badge') }}</span>
          <span>{{ t('programs.exercise_count', exerciseCount) }}</span>
          <span>{{ t('workout.set_count', totalSets) }}</span>
          <span v-if="durationDisplay">{{ durationDisplay }}</span>
          <span v-if="volumeDisplay">{{ volumeDisplay }}</span>
        </div>
      </div>
      <!-- Chevron -->
      <svg
        class="h-4 w-4 text-mu transition-transform shrink-0"
        :class="{ 'rotate-180': expanded }"
        xmlns="http://www.w3.org/2000/svg"
        fill="none"
        viewBox="0 0 24 24"
        stroke="currentColor"
        stroke-width="2"
      >
        <path stroke-linecap="round" stroke-linejoin="round" d="M19 9l-7 7-7-7" />
      </svg>
    </div>
    <button
      class="shrink-0 px-3 flex items-center text-mu hover:text-danger hover:bg-danger/10 transition-colors"
      :aria-label="t('history.delete')"
      :title="t('history.delete')"
      @click="emit('delete')"
    >
      <svg class="h-4 w-4" xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2">
        <path stroke-linecap="round" stroke-linejoin="round" d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16" />
      </svg>
    </button>
    </div>

    <!-- Expanded detail section -->
    <Transition name="expand">
      <div v-if="expanded" class="border-t border-line px-4 py-3 space-y-3">
        <div v-if="review" data-testid="history-review" class="rounded-xl bg-s2 border border-coach/40 p-3">
          <div class="text-[11px] font-semibold text-coacht">{{ t('coach.review_label') }}</div>
          <div class="mt-2 space-y-1.5 text-xs leading-snug text-tx">
            <div v-for="(bullet, index) in review.bullets" :key="index" class="flex gap-2">
              <span :class="['font-bold w-3 shrink-0', BULLET_MARKS[bullet.type].cls]">{{ BULLET_MARKS[bullet.type].mark }}</span>
              <span>{{ bullet.text }}</span>
            </div>
          </div>
        </div>
        <div
          v-for="block in historyBlocks"
          :key="block.key"
          :data-testid="block.supersetGroup ? 'history-superset' : 'history-exercise'"
          :class="block.supersetGroup ? 'border border-acc bg-acc/10 rounded-lg p-3 space-y-3' : ''"
        >
          <p v-if="block.supersetGroup" class="text-xs font-semibold uppercase tracking-wide text-acct">
            {{ t('history.superset') }}
          </p>
          <div v-for="group in block.exercises" :key="group.exerciseId">
          <RouterLink
            :to="`/exercises/${group.exerciseId}/history`"
            class="text-sm font-medium text-acct hover:text-tx hover:underline"
          >
            {{ group.displayName }}
          </RouterLink>
          <ul class="mt-1 space-y-0.5">
            <li
              v-for="s in group.sets"
              :key="s.set_number"
              class="text-xs text-mu flex items-center gap-1"
            >
              <span class="text-mu w-12">{{ t('programs.set_n', { n: s.set_number }) }}</span>
              <span>{{ formatWeight(s.weight_kg, s.reps) }}</span>
              <span v-if="s.is_warmup" class="text-mu text-[10px]">{{ t('history.warmup_short') }}</span>
            </li>
          </ul>
          </div>
        </div>
      </div>
    </Transition>
  </div>
</template>

<style scoped>
.expand-enter-active,
.expand-leave-active {
  transition: all 0.2s ease;
  overflow: hidden;
}
.expand-enter-from,
.expand-leave-to {
  opacity: 0;
  max-height: 0;
  padding-top: 0;
  padding-bottom: 0;
}
.expand-enter-to,
.expand-leave-from {
  opacity: 1;
  max-height: 900px;
}
</style>
