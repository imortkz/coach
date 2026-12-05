<script setup lang="ts">
import { ref, computed, watch, onMounted, onUnmounted, provide } from 'vue'
import { useI18n } from 'vue-i18n'
import { useWorkoutsStore } from '@/stores/workouts'
import { useProgramsStore } from '@/stores/programs'
import { useCoachStore } from '@/stores/coach'
import { useRestTimer } from '@/composables/useRestTimer'
import { useDisplayName } from '@/composables/useDisplayName'
import { useSwipeNav } from '@/composables/useSwipeNav'
import { buildSetRows, allRowsLogged, setLabels } from '@/composables/useSetRows'
import { lastTimeSummary } from '@/composables/useSetDraft'
import { apiFetch } from '@/lib/apiFetch'
import type { SetRowData } from '@/composables/useSetRows'
import type { Program, ProgramExercise, WorkoutSet, PreFillSet } from '@/types'
import ExerciseCard from './ExerciseCard.vue'
import SupersetCard from './SupersetCard.vue'
import RestTimer from './RestTimer.vue'
import type { RestNext } from './restNext'
import type { LoggedSet } from './loggedSet'
import CoachCard from './CoachCard.vue'
import UndoToast from './UndoToast.vue'
import WorkoutSummary from './WorkoutSummary.vue'
import ProgramPicker from './ProgramPicker.vue'
import BlockNav from './BlockNav.vue'
import ConfirmSheet from './ConfirmSheet.vue'
import ExerciseDrawer, { type DrawerBlock } from './ExerciseDrawer.vue'

const { t } = useI18n()
const { displayName } = useDisplayName()
const workoutsStore = useWorkoutsStore()
const programsStore = useProgramsStore()
const coach = useCoachStore()

const program = ref<Program | null>(null)
const finishing = ref(false)
const showSummary = ref(false)
// The workout is saved but the summary stays open for the coach's review.
const summarySaved = ref(false)
const restTimerSeconds = ref(120)
const restTimer = useRestTimer(restTimerSeconds.value)

// Reactive clock for elapsed time display
const now = ref(Date.now())
let tickInterval: ReturnType<typeof setInterval> | null = null

// Undo toast state
const undoToast = ref<{ message: string; undo: () => void } | null>(null)
let undoTimeoutId: ReturnType<typeof setTimeout> | null = null

// Track pending deletes for cleanup on navigation
const pendingDeletes = ref<Array<() => void>>([])

// Provide undo toast to children
provide('showUndoToast', showUndoToastFn)
provide('pendingDeletes', pendingDeletes)

function showUndoToastFn(message: string, undoFn: () => void, deleteFn: () => void, timeoutMs: number = 7000) {
  // Clear any existing undo toast
  if (undoTimeoutId !== null) {
    clearTimeout(undoTimeoutId)
    // Execute the previous pending delete immediately
    const prevDelete = pendingDeletes.value.shift()
    if (prevDelete) prevDelete()
  }

  undoToast.value = {
    message,
    undo: () => {
      if (undoTimeoutId !== null) clearTimeout(undoTimeoutId)
      undoTimeoutId = null
      undoFn()
      undoToast.value = null
      pendingDeletes.value = pendingDeletes.value.filter((d) => d !== deleteFn)
    },
  }

  pendingDeletes.value.push(deleteFn)
  undoTimeoutId = setTimeout(() => {
    deleteFn()
    undoToast.value = null
    undoTimeoutId = null
    pendingDeletes.value = pendingDeletes.value.filter((d) => d !== deleteFn)
  }, timeoutMs)
}

onMounted(async () => {
  // Fresh coach state for this workout; the status lookup is cached for the session.
  coach.resetTip()
  coach.resetReview()
  void coach.ensureStatus()

  // Tick every second so the duration clock stays live
  tickInterval = setInterval(() => {
    now.value = Date.now()
  }, 1000)

  // Fetch rest timer setting
  restTimerSeconds.value = await workoutsStore.fetchRestTimerSetting()

  if (workoutsStore.activeWorkout?.program_id) {
    try {
      program.value = await programsStore.fetchProgram(workoutsStore.activeWorkout.program_id)
      // Resume on the first block that still has work to do.
      const open = blockStates.value.findIndex((state) => !state.complete)
      currentIndex.value = Math.max(open, 0)
    } catch {
      // program fetch failed, we can still show sets without template info
    }
  }
})

onUnmounted(() => {
  coach.resetTip()
  coach.resetReview()
  if (advanceTimeoutId !== null) clearTimeout(advanceTimeoutId)
  if (tickInterval !== null) {
    clearInterval(tickInterval)
    tickInterval = null
  }
})

const timerDisabled = computed(() => program.value?.rest_timer_disabled ?? false)

const removedExerciseIds = ref(new Set<string>())
const skippedTemplateSets = ref(new Set<string>())

const orderedExercises = computed<ProgramExercise[]>(() => {
  if (!program.value) return []
  return [...program.value.exercises]
    .filter((pe) => !removedExerciseIds.value.has(pe.exercise_id))
    .sort((a, b) => a.order - b.order)
})

interface WorkoutBlock {
  key: string
  group: string | null
  letter: string | null
  members: ProgramExercise[]
}

const workoutBlocks = computed<WorkoutBlock[]>(() => {
  const result: WorkoutBlock[] = []
  const grouped = new Map<string, WorkoutBlock>()
  let supersets = 0
  orderedExercises.value.forEach((exercise, index) => {
    if (!exercise.superset_group) {
      result.push({ key: `exercise:${index}`, group: null, letter: null, members: [exercise] })
      return
    }
    let block = grouped.get(exercise.superset_group)
    if (!block) {
      block = {
        key: `superset:${exercise.superset_group}`,
        group: exercise.superset_group,
        letter: String.fromCharCode(65 + supersets++ % 26),
        members: [],
      }
      grouped.set(exercise.superset_group, block)
      result.push(block)
    }
    block.members.push(exercise)
  })
  return result
})

// Group logged sets by exercise_id
const setsByExercise = computed<Record<string, WorkoutSet[]>>(() => {
  const grouped: Record<string, WorkoutSet[]> = {}
  if (!workoutsStore.activeWorkout) return grouped
  for (const s of workoutsStore.activeWorkout.sets) {
    if (!grouped[s.exercise_id]) grouped[s.exercise_id] = []
    grouped[s.exercise_id].push(s)
  }
  return grouped
})

function getPreFillSets(exerciseId: string): PreFillSet[] {
  return workoutsStore.preFill[exerciseId] ?? []
}

function getLoggedSets(exerciseId: string): WorkoutSet[] {
  return setsByExercise.value[exerciseId] ?? []
}

function getExtraSetNumbers(exerciseId: string): number[] {
  return extraSets.value
    .filter((e) => e.exerciseId === exerciseId)
    .map((e) => e.setNumber)
}

// Extra sets added by user (not yet logged, beyond template)
const extraSets = ref<Array<{
  exerciseId: string
  setNumber: number
}>>([])

const blockStates = computed(() => workoutBlocks.value.map((block) => {
  const rowsByMember = block.members.map((member) => buildSetRows({
    exerciseId: member.exercise_id,
    templateSets: member.sets,
    loggedSets: getLoggedSets(member.exercise_id),
    preFillSets: getPreFillSets(member.exercise_id),
    extraSetNumbers: getExtraSetNumbers(member.exercise_id),
    skippedTemplateSets: skippedTemplateSets.value,
  }))
  const rows = rowsByMember.flat()
  const working = rows.filter((row) => !row.isWarmup)
  return {
    rowsByMember,
    complete: allRowsLogged(rows),
    doneSets: working.filter((row) => row.loggedSet).length,
    totalSets: working.length,
  }
}))

// Block in focus (a block is one exercise or one whole superset).
const currentIndex = ref(0)
const focusIndex = computed(() => Math.min(currentIndex.value, Math.max(workoutBlocks.value.length - 1, 0)))
const currentBlock = computed(() => workoutBlocks.value[focusIndex.value] ?? null)
const showDrawer = ref(false)

function blockLabel(block: WorkoutBlock | undefined): string | null {
  if (!block) return null
  return block.letter ? `${t('programs.superset_label')} ${block.letter}` : displayName(block.members[0].exercise!)
}
const prevLabel = computed(() => blockLabel(workoutBlocks.value[focusIndex.value - 1]))
const nextLabel = computed(() => blockLabel(workoutBlocks.value[focusIndex.value + 1]))

function goPrev() {
  if (restTimer.isRunning.value) return
  if (focusIndex.value > 0) currentIndex.value = focusIndex.value - 1
}
function goNext() {
  if (restTimer.isRunning.value) return
  if (focusIndex.value < workoutBlocks.value.length - 1) currentIndex.value = focusIndex.value + 1
}
function goTo(index: number) {
  currentIndex.value = index
  showDrawer.value = false
}

// After the last set of a block is logged, move on to the next unfinished block.
const ADVANCE_DELAY_MS = 350
let advanceTimeoutId: ReturnType<typeof setTimeout> | null = null

watch(
  () => [currentBlock.value?.key ?? null, blockStates.value[focusIndex.value]?.complete ?? false] as const,
  ([key, complete], [prevKey, prevComplete]) => {
    if (key === null || key !== prevKey || prevComplete || !complete) return
    if (advanceTimeoutId !== null) clearTimeout(advanceTimeoutId)
    advanceTimeoutId = setTimeout(() => {
      advanceTimeoutId = null
      if (currentBlock.value?.key !== key) return
      const total = blockStates.value.length
      for (let step = 1; step < total; step++) {
        const candidate = (focusIndex.value + step) % total
        if (!blockStates.value[candidate].complete) {
          currentIndex.value = candidate
          return
        }
      }
    }, ADVANCE_DELAY_MS)
  },
)

const drawerBlocks = computed<DrawerBlock[]>(() => workoutBlocks.value.map((block, index) => {
  const state = blockStates.value[index]
  return {
    key: block.key,
    letter: block.letter,
    members: block.members,
    status: index === focusIndex.value ? 'current' : state.complete ? 'done' : 'todo',
    doneSets: state.doneSets,
    totalSets: state.totalSets,
    summaries: block.members.map((member, i) => {
      const done = state.rowsByMember[i]
        .filter((row) => row.loggedSet && !row.isWarmup)
        .map((row) => `${row.loggedSet!.weight_kg ?? '—'}×${row.loggedSet!.reps ?? '—'}`)
      if (done.length > 0) return done.join(' · ')
      const last = lastTimeSummary(getPreFillSets(member.exercise_id))
      return last ? t('workout.drawer_not_started', { sets: last }) : ''
    }),
  }
}))
const drawerDoneSets = computed(() => blockStates.value.reduce((sum, state) => sum + state.doneSets, 0))
const drawerTotalSets = computed(() => blockStates.value.reduce((sum, state) => sum + state.totalSets, 0))

const rootEl = ref<HTMLElement | null>(null)
useSwipeNav(rootEl, goNext, goPrev)

function handleAddSet(exerciseId: string) {
  const loggedNums = getLoggedSets(exerciseId).map((s) => s.set_number)
  const pe = orderedExercises.value.find((e) => e.exercise_id === exerciseId)
  const templateNums = pe ? pe.sets.map((s) => s.set_number) : []
  const existingExtraNums = extraSets.value
    .filter((e) => e.exerciseId === exerciseId)
    .map((e) => e.setNumber)
  const allNums = [...loggedNums, ...templateNums, ...existingExtraNums]
  const nextNum = allNums.length > 0 ? Math.max(...allNums) + 1 : 1
  extraSets.value.push({ exerciseId, setNumber: nextNum })
}

// Round of the superset that has just been finished, shown on the rest screen.
const restRound = ref<{ n: number; total: number } | null>(null)

function handleSetLogged(logged: LoggedSet) {
  // Advice for the previous set is out of date as soon as a new one is logged.
  coach.resetTip()
  // Start rest timer after a set is logged (unless disabled for this program)
  if (!timerDisabled.value) {
    const state = blockStates.value[focusIndex.value]
    restRound.value = currentBlock.value?.group && state ? roundProgress(state.rowsByMember.flat()) : null
    restTimer.start(restTimerSeconds.value)
    // The coach only speaks during a rest, and never holds it up.
    if (workoutsStore.activeWorkout) {
      void coach.requestTip({
        workoutId: workoutsStore.activeWorkout.id,
        lastSetId: logged.setId,
        exerciseId: logged.exerciseId,
        supersetGroup: logged.supersetGroup,
      })
    }
  }
}

function roundProgress(rows: SetRowData[]): { n: number; total: number } {
  const numbers = [...new Set(rows.map((row) => row.setNumber))]
  const done = numbers.filter((n) => rows.filter((row) => row.setNumber === n).every((row) => row.loggedSet)).length
  return { n: done, total: numbers.length }
}

// What to do once the rest is over: the next open set (or superset round) in the
// current block, or in the next unfinished one when this block is complete.
const restNext = computed<RestNext | null>(() => {
  const total = workoutBlocks.value.length
  for (let step = 0; step < total; step++) {
    const index = (focusIndex.value + step) % total
    const state = blockStates.value[index]
    if (state.complete) continue
    const block = workoutBlocks.value[index]
    const allRows = state.rowsByMember.flat()
    const openNumber = Math.min(...allRows.filter((row) => !row.loggedSet).map((row) => row.setNumber))
    const items = block.members.flatMap((member, i) => {
      const row = state.rowsByMember[i].find((candidate) => candidate.setNumber === openNumber && !candidate.loggedSet)
      return row ? [{ member, row, letter: block.letter ? `${block.letter}${i + 1}` : null }] : []
    })
    const first = items[0].row
    const labels = setLabels(state.rowsByMember[block.members.indexOf(items[0].member)], '')
    const position = block.group
      ? t('workout.round_position', { n: [...new Set(allRows.map((row) => row.setNumber))].sort((a, b) => a - b).indexOf(openNumber) + 1 })
      : first.isWarmup
        ? t('workout.warmup_position')
        : t('workout.set_position', { n: labels.get(first.setNumber) })
    return {
      title: blockLabel(block) ?? '',
      position,
      items: items.map(({ member, row, letter }) => ({
        letter,
        name: displayName(member.exercise!),
        value: `${row.preFillSet?.weight_kg ?? row.templateSet?.target_weight_kg ?? '—'} × ${row.preFillSet?.reps ?? row.templateSet?.target_reps ?? '—'}`,
      })),
    }
  }
  return null
})

function handleDeleteSet(setId: string) {
  if (!workoutsStore.activeWorkout) return
  // Optimistic removal
  const removedSet = workoutsStore.activeWorkout.sets.find((s) => s.id === setId)
  if (!removedSet) return
  workoutsStore.activeWorkout.sets = workoutsStore.activeWorkout.sets.filter((s) => s.id !== setId)

  showUndoToastFn(
    t('workout.toast_set_deleted'),
    () => {
      // Undo: restore the set locally
      if (workoutsStore.activeWorkout) {
        workoutsStore.activeWorkout.sets.push(removedSet)
      }
    },
    () => {
      // Permanently delete on server
      workoutsStore.deleteSet(setId).catch(() => {
        // If server delete fails, the set is already removed locally.
        // Could restore, but set was already removed from UI.
      })
    },
  )
}

function handleRemoveExtra(exerciseId: string, setNumber: number) {
  extraSets.value = extraSets.value.filter(
    (e) => !(e.exerciseId === exerciseId && e.setNumber === setNumber)
  )
}

function handleRemoveTemplate({ exerciseId, setNumber }: { exerciseId: string; setNumber: number }) {
  const key = `${exerciseId}:${setNumber}`
  skippedTemplateSets.value.add(key)
  // Trigger reactivity: replace the set with a new instance
  skippedTemplateSets.value = new Set(skippedTemplateSets.value)

  showUndoToastFn(
    t('workout.toast_set_skipped'),
    () => {
      // Undo: restore the template set row
      skippedTemplateSets.value.delete(key)
      skippedTemplateSets.value = new Set(skippedTemplateSets.value)
    },
    () => {
      // No backend call — template sets are never logged
    },
  )
}

function handleRemoveExercise(exerciseId: string) {
  if (!workoutsStore.activeWorkout) return
  removedExerciseIds.value.add(exerciseId)
  workoutsStore.deleteExerciseSets(exerciseId)
}

function handleRemoveBlock(index: number) {
  const block = workoutBlocks.value[index]
  if (!block) return
  // Keep focus on the same block when an earlier one disappears.
  if (index < currentIndex.value) currentIndex.value -= 1
  for (const member of block.members) handleRemoveExercise(member.exercise_id)
}

// Discard workout state
const discarding = ref(false)

const showDiscardConfirm = ref(false)

// The ✕ reads as "close", so with logged sets ask first (in-app sheet).
function handleDiscard() {
  if (!workoutsStore.activeWorkout) return
  if (workoutsStore.activeWorkout.sets.length > 0) {
    showDiscardConfirm.value = true
    return
  }
  discardWorkout()
}

function confirmDiscard() {
  showDiscardConfirm.value = false
  discardWorkout()
}

function discardWorkout() {
  if (!workoutsStore.activeWorkout) return
  const workoutId = workoutsStore.activeWorkout.id
  discarding.value = true

  showUndoToastFn(
    t('workout.toast_workout_discarded'),
    () => {
      // Undo: restore workout
      discarding.value = false
    },
    () => {
      // Permanently delete on server, then clear store
      apiFetch(`/api/workouts/${workoutId}`, { method: 'DELETE' }).catch(() => {})
      workoutsStore.activeWorkout = null
      workoutsStore.preFill = {}
      discarding.value = false
    },
  )
}

defineExpose({ flushPendingDeletes, discarding })

// Display names for the finish summary (records), keyed by exercise id.
const exerciseNames = computed<Record<string, string>>(() => {
  const out: Record<string, string> = {}
  for (const pe of program.value?.exercises ?? []) {
    if (pe.exercise) out[pe.exercise_id] = displayName(pe.exercise)
  }
  return out
})

function handleFinish() {
  showSummary.value = true
}

async function handleConfirmFinish() {
  finishing.value = true
  try {
    const completed = await workoutsStore.completeWorkout()
    await coach.ensureStatus()
    if (coach.reviewWanted) {
      // Keep the summary open: the review is requested now and shown when it arrives.
      coach.resetTip()
      summarySaved.value = true
      void coach.requestReview(completed.id)
    } else {
      handleCloseSummary()
    }
  } catch {
    // error set in store
  } finally {
    finishing.value = false
  }
}

function handleCloseSummary() {
  coach.resetReview()
  workoutsStore.activeWorkout = null
  workoutsStore.preFill = {}
  showSummary.value = false
  summarySaved.value = false
}

function handleCancelFinish() {
  showSummary.value = false
}

// Flush pending deletes on unmount
function flushPendingDeletes() {
  if (undoTimeoutId !== null) {
    clearTimeout(undoTimeoutId)
    undoTimeoutId = null
  }
  for (const deleteFn of pendingDeletes.value) {
    deleteFn()
  }
  pendingDeletes.value = []
  undoToast.value = null
}

// Compute total logged sets count
const totalLoggedSets = computed(() => {
  return workoutsStore.activeWorkout?.sets.length ?? 0
})

// Duration since workout started, as m:ss / h:mm:ss
const durationText = computed(() => {
  if (!workoutsStore.activeWorkout?.started_at) return ''
  const raw = workoutsStore.activeWorkout.started_at
  const start = new Date(raw.endsWith('Z') ? raw : raw + 'Z').getTime()
  const secs = Math.max(0, Math.floor((now.value - start) / 1000))
  const pad = (n: number) => String(n).padStart(2, '0')
  const h = Math.floor(secs / 3600)
  const m = Math.floor((secs % 3600) / 60)
  return h > 0 ? `${h}:${pad(m)}:${pad(secs % 60)}` : `${pad(m)}:${pad(secs % 60)}`
})
</script>

<template>
  <div
    ref="rootEl"
    class="max-w-md mx-auto flex flex-col -mt-4 min-h-[calc(100dvh-7.5rem)]"
  >
    <!-- Workout Summary modal -->
    <WorkoutSummary
      v-if="showSummary && workoutsStore.activeWorkout"
      :workout="workoutsStore.activeWorkout"
      :program-name="program?.name ?? t('workout.default_program_name')"
      :exercise-names="exerciseNames"
      :saving="finishing"
      :saved="summarySaved"
      @confirm="handleConfirmFinish"
      @cancel="handleCancelFinish"
      @close="handleCloseSummary"
    />

    <template v-if="!discarding">
      <!-- Sticky header: discard, title + clock, finish; progress strip below -->
      <div class="sticky top-0 z-20 bg-bg -mx-4 px-4 pt-1 pb-3">
        <div class="flex items-center justify-between">
          <button
            type="button"
            data-testid="discard-btn"
            class="w-11 h-11 -ml-3 flex items-center justify-center text-mu hover:text-danger"
            :title="t('workout.discard_title')"
            :aria-label="t('workout.discard_title')"
            @click="handleDiscard"
          >
            ✕
          </button>
          <div class="text-center min-w-0">
            <h1 class="text-sm font-semibold text-tx truncate">
              {{ program?.name ?? t('workout.default_program_name') }}
            </h1>
            <p class="text-[11px] text-mu tabular-nums">
              <span v-if="durationText">{{ durationText }} &middot; </span>{{ t('workout.sets_logged', totalLoggedSets) }}
            </p>
          </div>
          <button
            type="button"
            data-testid="finish-btn"
            class="h-11 px-3 -mr-3 text-sm font-semibold text-acct disabled:opacity-50"
            :disabled="finishing"
            @click="handleFinish"
          >
            {{ finishing ? t('workout.finishing') : t('workout.finish_short') }}
          </button>
        </div>

        <div
          v-if="workoutBlocks.length > 0"
          data-testid="block-progress"
          role="progressbar"
          :aria-label="t('workout.block_progress')"
          :aria-valuenow="focusIndex + 1"
          :aria-valuemin="1"
          :aria-valuemax="workoutBlocks.length"
          class="mt-1 flex gap-1"
        >
          <div
            v-for="(block, index) in workoutBlocks"
            :key="block.key"
            :data-state="index === focusIndex ? 'current' : blockStates[index].complete ? 'done' : 'todo'"
            class="h-1 rounded"
            :style="{ flex: block.members.length }"
            :class="index === focusIndex ? 'bg-acc' : blockStates[index].complete ? 'bg-ok' : 'bg-s3'"
          />
        </div>
      </div>

      <!-- Rest: replaces the block in focus until it ends or is skipped -->
      <RestTimer
        v-if="restTimer.isRunning.value"
        :remaining="restTimer.remaining.value"
        :total-seconds="restTimer.total.value"
        :round="restRound"
        :next="restNext"
        @skip="restTimer.skip()"
        @adjust="restTimer.adjust($event)"
      />

      <!-- Block in focus -->
      <div v-else-if="currentBlock" class="mt-3 flex-1 flex flex-col">
        <SupersetCard
          v-if="currentBlock.group"
          :key="currentBlock.key"
          :members="currentBlock.members"
          :letter="currentBlock.letter ?? 'A'"
          :logged-sets="workoutsStore.activeWorkout?.sets ?? []"
          :pre-fill="workoutsStore.preFill"
          :extra-set-numbers="extraSets"
          :skipped-template-sets="skippedTemplateSets"
          @add-set="handleAddSet"
          @set-logged="handleSetLogged"
          @delete-set="handleDeleteSet"
          @remove-extra="handleRemoveExtra"
          @remove-template="handleRemoveTemplate"
        >
          <template #coach>
            <CoachCard variant="tail" />
          </template>
          <template #nav>
            <BlockNav :prev-label="prevLabel" :next-label="nextLabel" @prev="goPrev" @next="goNext" @all="showDrawer = true" />
          </template>
        </SupersetCard>
        <ExerciseCard
          v-else
          :key="currentBlock.key"
          :exercise="currentBlock.members[0].exercise!"
          :position="{ n: focusIndex + 1, total: workoutBlocks.length }"
          :logged-sets="getLoggedSets(currentBlock.members[0].exercise_id)"
          :template-sets="currentBlock.members[0].sets"
          :pre-fill-sets="getPreFillSets(currentBlock.members[0].exercise_id)"
          :extra-set-numbers="getExtraSetNumbers(currentBlock.members[0].exercise_id)"
          :skipped-template-sets="skippedTemplateSets"
          @add-set="handleAddSet"
          @set-logged="handleSetLogged"
          @delete-set="handleDeleteSet"
          @remove-extra="handleRemoveExtra"
          @remove-template="handleRemoveTemplate"
        >
          <template #coach>
            <CoachCard variant="tail" />
          </template>
          <template #nav>
            <BlockNav :prev-label="prevLabel" :next-label="nextLabel" @prev="goPrev" @next="goNext" @all="showDrawer = true" />
          </template>
        </ExerciseCard>
      </div>

      <div v-else class="text-center py-12 text-mu">
        <p>{{ t('workout.loading_exercises') }}</p>
        <button
          v-if="program"
          type="button"
          class="mt-3 h-11 px-4 text-sm font-medium text-acct"
          @click="showDrawer = true"
        >
          {{ t('workout.all_exercises') }}
        </button>
      </div>

      <ExerciseDrawer
        :open="showDrawer"
        :title="program?.name ?? t('workout.default_program_name')"
        :blocks="drawerBlocks"
        :done-sets="drawerDoneSets"
        :total-sets="drawerTotalSets"
        @close="showDrawer = false"
        @select="goTo"
        @remove="handleRemoveBlock"
        @add-set="handleAddSet"
      />
    </template>

    <!-- Show programs list (non-interactive) during discard countdown -->
    <ProgramPicker v-else class="pointer-events-none opacity-75" />

    <!-- Undo Toast: top of screen so it never covers the action bar -->
    <UndoToast
      :message="undoToast?.message ?? ''"
      :visible="undoToast !== null"
      offset-class="top-24"
      @undo="undoToast?.undo()"
    />
    <ConfirmSheet
      :open="showDiscardConfirm"
      :title="t('workout.discard_title') + '?'"
      :message="t('workout.discard_confirm', { n: workoutsStore.activeWorkout?.sets.length ?? 0 })"
      :confirm-label="t('workout.discard')"
      :cancel-label="t('workout.discard_keep')"
      @confirm="confirmDiscard"
      @cancel="showDiscardConfirm = false"
    />
  </div>
</template>
