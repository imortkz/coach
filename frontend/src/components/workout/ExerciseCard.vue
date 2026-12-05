<script setup lang="ts">
import { ref, computed } from 'vue'
import type { Exercise, WorkoutSet, ProgramSet, PreFillSet, SuggestionInfo } from '@/types'
import { useI18n } from 'vue-i18n'
import { useWorkoutsStore } from '@/stores/workouts'
import { useDisplayName } from '@/composables/useDisplayName'
import { buildSetRows, firstOpenRow, setLabels, setProgress } from '@/composables/useSetRows'
import { useSetDraft, recommendationFor, lastTimeSummary, type DraftSource } from '@/composables/useSetDraft'
import SetEntry from './SetEntry.vue'
import type { LoggedSet } from './loggedSet'

const { t } = useI18n()
const { displayName } = useDisplayName()

const props = withDefaults(defineProps<{
  exercise: Exercise
  loggedSets: WorkoutSet[]
  templateSets: ProgramSet[]
  preFillSets: PreFillSet[]
  extraSetNumbers?: number[]
  skippedTemplateSets?: Set<string>
  position?: { n: number; total: number } | null
}>(), {
  extraSetNumbers: () => [],
  skippedTemplateSets: () => new Set<string>(),
  position: null,
})

const emit = defineEmits<{
  addSet: [exerciseId: string]
  setLogged: [payload: LoggedSet]
  deleteSet: [setId: string]
  removeExtra: [exerciseId: string, setNumber: number]
  removeTemplate: [payload: { exerciseId: string; setNumber: number }]
}>()

const workoutsStore = useWorkoutsStore()
const showGif = ref(false)
const selectedSetNumber = ref<number | null>(null)
const submitting = ref(false)

const setRows = computed(() => buildSetRows({
  exerciseId: props.exercise.id,
  templateSets: props.templateSets,
  loggedSets: props.loggedSets,
  preFillSets: props.preFillSets,
  extraSetNumbers: props.extraSetNumbers,
  skippedTemplateSets: props.skippedTemplateSets,
}))

const labels = computed(() => setLabels(setRows.value, t('workout.warmup_short')))

// Suggestion for this exercise from the store
const exerciseSuggestion = computed<SuggestionInfo | null>(() => {
  return workoutsStore.suggestions[props.exercise.id] ?? null
})

// The suggestion sits on the first uncompleted non-warmup set
const suggestionSetNumber = computed<number | null>(() => {
  if (!exerciseSuggestion.value) return null
  return setRows.value.find((row) => !row.isWarmup && !row.loggedSet)?.setNumber ?? null
})

// The row in focus: a tapped one, otherwise the first set not yet logged.
const activeRow = computed(() => {
  const selected = setRows.value.find((row) => row.setNumber === selectedSetNumber.value)
  return selected ?? firstOpenRow(setRows.value)
})

// The coach's proposal applies to the next open set only, not to one tapped for editing.
const coachOverride = computed(() => {
  const row = activeRow.value
  if (!row || row.loggedSet || row.setNumber !== firstOpenRow(setRows.value)?.setNumber) return null
  return workoutsStore.draftOverrides[props.exercise.id] ?? null
})

const draftSource = computed<DraftSource | null>(() => activeRow.value && {
  exerciseId: props.exercise.id,
  row: activeRow.value,
  suggestion: exerciseSuggestion.value,
  showSuggestion: activeRow.value.setNumber === suggestionSetNumber.value,
  override: coachOverride.value,
})

const draft = useSetDraft(draftSource)
const isEditing = computed(() => activeRow.value?.loggedSet != null)
const recommendation = computed(() => recommendationFor(draftSource.value, props.exercise.is_assisted, t))
const lastTime = computed(() => lastTimeSummary(props.preFillSets))

const secondary = computed<'delete' | 'skip' | 'remove' | null>(() => {
  const row = activeRow.value
  if (!row) return null
  if (row.loggedSet) return 'delete'
  return row.isExtra ? 'remove' : 'skip'
})

function displayed(row: (typeof setRows.value)[number]) {
  if (row.setNumber === activeRow.value?.setNumber) {
    return { weight: draft.weight.value, reps: draft.reps.value, rpe: draft.rpe.value }
  }
  if (row.loggedSet) return { weight: row.loggedSet.weight_kg, reps: row.loggedSet.reps, rpe: row.loggedSet.rpe }
  return {
    weight: row.preFillSet?.weight_kg ?? row.templateSet?.target_weight_kg ?? null,
    reps: row.preFillSet?.reps ?? row.templateSet?.target_reps ?? null,
    rpe: null,
  }
}

async function handleRecord() {
  const row = activeRow.value
  if (!row || submitting.value) return
  submitting.value = true
  try {
    if (row.loggedSet) {
      await workoutsStore.updateSet(row.loggedSet.id, {
        weight_kg: draft.weight.value,
        reps: draft.reps.value,
        rpe: draft.rpe.value,
      })
    } else {
      const created = await workoutsStore.logSet({
        exercise_id: props.exercise.id,
        set_number: row.setNumber,
        weight_kg: draft.weight.value,
        reps: draft.reps.value,
        is_warmup: row.isWarmup,
        rpe: row.showRpe ? draft.rpe.value : null,
      })
      emit('setLogged', { setId: created.id, exerciseId: props.exercise.id, supersetGroup: null })
    }
    selectedSetNumber.value = null
  } catch {
    // error is set in store
  } finally {
    submitting.value = false
  }
}

function handleSecondary() {
  const row = activeRow.value
  if (!row) return
  selectedSetNumber.value = null
  if (row.loggedSet) emit('deleteSet', row.loggedSet.id)
  else if (row.isExtra) emit('removeExtra', props.exercise.id, row.setNumber)
  else emit('removeTemplate', { exerciseId: props.exercise.id, setNumber: row.setNumber })
}
</script>

<template>
  <div class="flex-1 flex flex-col">
    <!-- Exercise header -->
    <div class="flex justify-between items-start gap-3">
      <div class="min-w-0">
        <div class="text-[11px] text-mu uppercase tracking-wider">
          <template v-if="position">{{ t('workout.block_of', { n: position.n, total: position.total }) }} · </template>{{ t('muscle_groups.' + exercise.muscle_group) }} · {{ exercise.equipment }}
        </div>
        <h2 class="text-2xl font-bold mt-1 text-tx">{{ displayName(exercise) }}</h2>
      </div>
      <!-- How-to (demo gif) button — only when a demo gif exists -->
      <button
        v-if="exercise.gif_url"
        data-testid="how-to-btn"
        class="w-11 h-11 shrink-0 rounded-full flex items-center justify-center transition-colors"
        :class="showGif ? 'text-acct bg-acc/15' : 'bg-s2 text-mu hover:text-tx'"
        :aria-pressed="showGif"
        :title="t('exercises.how_to')"
        :aria-label="t('exercises.how_to')"
        @click="showGif = !showGif"
      >
        <svg class="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
          <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2"
            d="M14.752 11.168l-3.197-2.132A1 1 0 0010 9.87v4.263a1 1 0 001.555.832l3.197-2.132a1 1 0 000-1.664z" />
          <circle cx="12" cy="12" r="9" stroke-width="2" />
        </svg>
      </button>
    </div>

    <!-- Demo gif (revealed on request) -->
    <div v-if="showGif && exercise.gif_url" class="mt-3 rounded-2xl bg-s2 p-3">
      <img
        data-testid="how-to-gif"
        :src="exercise.gif_url"
        :alt="displayName(exercise)"
        class="w-full max-w-xs mx-auto rounded-lg block"
        @error="showGif = false"
      />
    </div>

    <!-- Sets table -->
    <div class="mt-3 rounded-2xl bg-s1 border border-line overflow-hidden text-sm">
      <div class="grid grid-cols-[36px_1fr_1fr_54px_36px] px-3 py-2 text-[11px] text-mu border-b border-line">
        <span>{{ t('workout.col_set') }}</span>
        <span>{{ t('workout.col_weight') }}</span>
        <span>{{ t('workout.col_reps') }}</span>
        <span>{{ t('workout.col_rpe') }}</span>
        <span></span>
      </div>
      <button
        v-for="row in setRows"
        :key="row.setNumber"
        type="button"
        :data-testid="`set-row-${row.setNumber}`"
        :aria-current="row.setNumber === activeRow?.setNumber ? 'true' : undefined"
        class="grid w-full grid-cols-[36px_1fr_1fr_54px_36px] items-center px-3 min-h-10 text-left tabular-nums border-l-2 transition-colors"
        :class="[
          row.setNumber === activeRow?.setNumber ? 'bg-acc/10 border-acc' : 'border-transparent',
          row.loggedSet || row.setNumber === activeRow?.setNumber ? 'text-tx' : 'text-mu/60',
        ]"
        @click="selectedSetNumber = row.setNumber"
      >
        <span :class="row.setNumber === activeRow?.setNumber ? 'text-acct font-bold' : 'text-mu'">
          {{ labels.get(row.setNumber) }}
        </span>
        <span :class="row.setNumber === activeRow?.setNumber && 'font-semibold'">{{ displayed(row).weight ?? '—' }}</span>
        <span :class="row.setNumber === activeRow?.setNumber && 'font-semibold'">{{ displayed(row).reps ?? '—' }}</span>
        <span class="text-mu">{{ displayed(row).rpe ?? (row.loggedSet || row.setNumber === activeRow?.setNumber ? '·' : '') }}</span>
        <span class="flex items-center justify-end gap-1">
          <span
            v-if="setProgress(row, exercise.is_assisted) === 'up'"
            data-testid="progress-up"
            class="text-ok text-xs font-bold leading-none"
          >▲</span>
          <span
            v-else-if="setProgress(row, exercise.is_assisted) === 'down'"
            data-testid="progress-down"
            class="text-danger text-xs font-bold leading-none"
          >▼</span>
          <span v-if="row.loggedSet" class="text-ok">✓</span>
        </span>
      </button>
      <div class="flex items-center justify-between gap-2 pl-3 border-t border-line">
        <span v-if="lastTime" data-testid="last-time" class="text-[11px] leading-tight text-mu min-w-0 py-1">
          {{ t('workout.last_time_full', { sets: lastTime }) }}
        </span>
        <span v-else />
        <button
          type="button"
          data-testid="add-set"
          class="h-10 px-3 shrink-0 text-sm text-acct font-medium hover:bg-acc/10 transition-colors"
          @click="emit('addSet', exercise.id)"
        >
          {{ t('workout.add_set') }}
        </button>
      </div>
    </div>

    <!-- Coach advice that outlived the rest -->
    <slot name="coach" />

    <!-- Entry for the set in focus -->
    <div v-if="activeRow" class="mt-3">
      <SetEntry
        v-model:weight="draft.weight.value"
        v-model:reps="draft.reps.value"
        v-model:rpe="draft.rpe.value"
        :show-rpe="activeRow.showRpe"
        :recommendation="recommendation"
        :target-reps="activeRow.templateSet?.target_reps ?? null"
        :secondary="secondary"
        @secondary="handleSecondary"
      />
    </div>
    <p v-else data-testid="all-done" class="mt-4 text-center text-sm font-medium text-ok">
      ✓ {{ t('workout.all_done') }}
    </p>

    <!-- Sticky footer: primary action + block navigation -->
    <div class="sticky bottom-[var(--tabbar-h)] mt-auto pt-2 pb-1 bg-bg">
      <button
        v-if="activeRow"
        type="button"
        data-testid="record-btn"
        :disabled="submitting"
        class="h-12 w-full rounded-2xl bg-acc text-black font-bold text-lg flex items-center justify-center disabled:opacity-60"
        @click="handleRecord"
      >
        ✓ {{ isEditing ? t('workout.save_set') : t('workout.log_set') }}
      </button>
      <slot name="nav" />
    </div>
  </div>
</template>
