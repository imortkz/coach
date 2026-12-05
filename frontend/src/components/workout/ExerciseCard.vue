<script setup lang="ts">
import { ref, computed } from 'vue'
import type { Exercise, WorkoutSet, ProgramSet, PreFillSet, SuggestionInfo } from '@/types'
import { useI18n } from 'vue-i18n'
import { useWorkoutsStore } from '@/stores/workouts'
import { useDisplayName } from '@/composables/useDisplayName'
import { buildSetRows } from '@/composables/useSetRows'
import SetRow from './SetRow.vue'

const { t } = useI18n()
const { displayName } = useDisplayName()

const props = withDefaults(defineProps<{
  exercise: Exercise
  loggedSets: WorkoutSet[]
  templateSets: ProgramSet[]
  preFillSets: PreFillSet[]
  extraSetNumbers?: number[]
  skippedTemplateSets?: Set<string>
}>(), {
  extraSetNumbers: () => [],
  skippedTemplateSets: () => new Set<string>(),
})

const emit = defineEmits<{
  addSet: [exerciseId: string]
  setLogged: []
  deleteSet: [setId: string]
  removeExtra: [exerciseId: string, setNumber: number]
  removeExercise: [exerciseId: string]
  removeTemplate: [payload: { exerciseId: string; setNumber: number }]
}>()

const workoutsStore = useWorkoutsStore()
const showRemoveConfirm = ref(false)
const showMenu = ref(false)
const showGif = ref(false)

const setRows = computed(() => buildSetRows({
  exerciseId: props.exercise.id,
  templateSets: props.templateSets,
  loggedSets: props.loggedSets,
  preFillSets: props.preFillSets,
  extraSetNumbers: props.extraSetNumbers,
  skippedTemplateSets: props.skippedTemplateSets,
}))

// Suggestion for this exercise from the store
const exerciseSuggestion = computed<SuggestionInfo | null>(() => {
  return workoutsStore.suggestions[props.exercise.id] ?? null
})

// Determine which set number should show the suggestion indicator (first uncompleted non-warmup set)
const suggestionSetNumber = computed<number | null>(() => {
  if (!exerciseSuggestion.value) return null
  for (const row of setRows.value) {
    if (!row.isWarmup && !row.loggedSet) {
      return row.setNumber
    }
  }
  return null
})

async function handleComplete(payload: {
  exercise_id: string
  set_number: number
  weight_kg: number | null
  reps: number | null
  is_warmup: boolean
}) {
  try {
    await workoutsStore.logSet(payload)
    emit('setLogged')
  } catch {
    // error is set in store
  }
}

async function handleUpdate(payload: { setId: string; weight_kg: number | null; reps: number | null; rpe: number | null }) {
  try {
    await workoutsStore.updateSet(payload.setId, {
      weight_kg: payload.weight_kg,
      reps: payload.reps,
      rpe: payload.rpe,
    })
  } catch {
    // error is set in store
  }
}

function handleDeleteSet(setId: string) {
  emit('deleteSet', setId)
}

function handleRemoveExtra(setNumber: number) {
  emit('removeExtra', props.exercise.id, setNumber)
}

function handleRemoveTemplate(payload: { exerciseId: string; setNumber: number }) {
  emit('removeTemplate', payload)
}

function handleAddSet() {
  emit('addSet', props.exercise.id)
}

function handleRemoveClick() {
  showMenu.value = false
  showRemoveConfirm.value = true
}

function confirmRemove() {
  showRemoveConfirm.value = false
  emit('removeExercise', props.exercise.id)
}

function cancelRemove() {
  showRemoveConfirm.value = false
}
</script>

<template>
  <div class="border border-line rounded-lg overflow-hidden">
    <!-- Exercise header -->
    <div class="px-4 py-3 bg-s2/60 border-b border-line flex items-center justify-between">
      <div>
        <h3 class="font-semibold text-tx">{{ displayName(exercise) }}</h3>
        <p class="text-xs text-mu mt-0.5">{{ t('muscle_groups.' + exercise.muscle_group) }} &middot; {{ exercise.equipment }}</p>
      </div>
      <div class="flex items-center gap-1">
      <!-- How-to (demo gif) button — only when a demo gif exists -->
      <button
        v-if="exercise.gif_url"
        data-testid="how-to-btn"
        class="flex items-center gap-1 h-8 px-2 text-xs font-medium rounded-lg transition-colors"
        :class="showGif ? 'text-acct bg-acc/15' : 'text-mu hover:text-tx hover:bg-acc/10'"
        :aria-pressed="showGif"
        :title="t('exercises.how_to')"
        @click="showGif = !showGif"
      >
        <svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
          <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2"
            d="M14.752 11.168l-3.197-2.132A1 1 0 0010 9.87v4.263a1 1 0 001.555.832l3.197-2.132a1 1 0 000-1.664z" />
          <circle cx="12" cy="12" r="9" stroke-width="2" />
        </svg>
        <span>{{ t('exercises.how_to') }}</span>
      </button>
      <!-- Menu button -->
      <div class="relative">
        <button
          class="w-8 h-8 flex items-center justify-center text-mu hover:text-mu rounded-lg hover:bg-s2 transition-colors"
          @click="showMenu = !showMenu"
        >
          <svg class="w-4 h-4" fill="currentColor" viewBox="0 0 20 20">
            <circle cx="10" cy="4" r="1.5" />
            <circle cx="10" cy="10" r="1.5" />
            <circle cx="10" cy="16" r="1.5" />
          </svg>
        </button>
        <!-- Dropdown menu -->
        <div
          v-if="showMenu"
          class="absolute right-0 top-full mt-1 bg-s1 border border-line rounded-lg shadow-lg py-1 z-20 min-w-[160px]"
        >
          <button
            class="w-full text-left px-3 py-2 text-sm text-danger hover:bg-danger/10 transition-colors"
            @click="handleRemoveClick"
          >
            Remove Exercise
          </button>
        </div>
        <!-- Click-away for menu -->
        <div
          v-if="showMenu"
          class="fixed inset-0 z-10"
          @click="showMenu = false"
        />
      </div>
      </div>
    </div>

    <!-- Demo gif (revealed on request) -->
    <div v-if="showGif && exercise.gif_url" class="px-4 py-3 bg-s2/60 border-b border-line">
      <img
        data-testid="how-to-gif"
        :src="exercise.gif_url"
        :alt="displayName(exercise)"
        class="w-full max-w-xs mx-auto rounded-lg block"
        @error="showGif = false"
      />
    </div>

    <!-- Remove confirmation -->
    <div
      v-if="showRemoveConfirm"
      class="px-4 py-3 bg-danger/10 border-b border-danger/30 flex items-center justify-between gap-2"
    >
      <p class="text-sm text-danger">Remove exercise and all its sets?</p>
      <div class="flex items-center gap-2 flex-shrink-0">
        <button
          class="px-3 py-1.5 text-xs font-medium text-bg bg-danger rounded-md hover:opacity-90 transition-colors"
          @click="confirmRemove"
        >
          Yes, Remove
        </button>
        <button
          class="px-3 py-1.5 text-xs font-medium text-mu bg-s1 border border-line rounded-md hover:bg-s2 transition-colors"
          @click="cancelRemove"
        >
          No
        </button>
      </div>
    </div>

    <!-- Set rows -->
    <div class="divide-y divide-line">
      <!-- Column header -->
      <div class="flex items-center gap-2 px-3 py-1.5 text-xs text-mu font-medium">
        <div class="w-8 text-center">Set</div>
        <div class="w-16 text-center">Weight</div>
        <div class="w-4"></div>
        <div class="w-1"></div>
        <div class="w-14 text-center">Reps</div>
        <div class="ml-auto w-8"></div>
      </div>

      <SetRow
        v-for="row in setRows"
        :key="`${exercise.id}-${row.setNumber}`"
        :set-number="row.setNumber"
        :logged-set="row.loggedSet"
        :template-set="row.templateSet"
        :pre-fill-set="row.preFillSet"
        :is-warmup="row.isWarmup"
        :is-extra="row.isExtra"
        :exercise-id="exercise.id"
        :is-assisted="exercise.is_assisted"
        :suggestion="exerciseSuggestion"
        :show-suggestion="row.setNumber === suggestionSetNumber"
        :show-rpe="row.showRpe"
        @complete="handleComplete"
        @update="handleUpdate"
        @delete="handleDeleteSet"
        @remove-extra="handleRemoveExtra"
        @remove-template="handleRemoveTemplate"
      />
    </div>

    <!-- Add Set button -->
    <button
      class="w-full px-4 py-2.5 text-sm text-acct hover:bg-acc/10 transition-colors border-t border-line font-medium"
      @click="handleAddSet"
    >
      + Add Set
    </button>
  </div>
</template>
