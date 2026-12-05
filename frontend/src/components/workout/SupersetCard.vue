<script setup lang="ts">
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { useWorkoutsStore } from '@/stores/workouts'
import { useDisplayName } from '@/composables/useDisplayName'
import { buildSetRows, firstOpenRow, setProgress, type SetRowData } from '@/composables/useSetRows'
import { useSetDraft, recommendationFor, type DraftSource } from '@/composables/useSetDraft'
import type { PreFillSet, ProgramExercise, WorkoutSet } from '@/types'
import SetEntry from './SetEntry.vue'
import type { LoggedSet } from './loggedSet'

const props = withDefaults(defineProps<{
  members: ProgramExercise[]
  loggedSets: WorkoutSet[]
  preFill: Record<string, PreFillSet[]>
  extraSetNumbers: Array<{ exerciseId: string; setNumber: number }>
  skippedTemplateSets: Set<string>
  letter?: string
}>(), {
  letter: 'A',
})

const emit = defineEmits<{
  addSet: [exerciseId: string]
  setLogged: [payload: LoggedSet]
  deleteSet: [setId: string]
  removeExtra: [exerciseId: string, setNumber: number]
  removeTemplate: [payload: { exerciseId: string; setNumber: number }]
}>()

const { t } = useI18n()
const { displayName } = useDisplayName()
const workoutsStore = useWorkoutsStore()

interface RoundItem {
  member: ProgramExercise
  row: SetRowData
}

interface Selection {
  exerciseId: string
  setNumber: number
}

const selected = ref<Selection | null>(null)
const gifFor = ref<string | null>(null)
const submitting = ref(false)

const rowsByMember = computed(() => props.members.map((member) => ({
  member,
  rows: buildSetRows({
    exerciseId: member.exercise_id,
    templateSets: member.sets,
    loggedSets: props.loggedSets.filter((set) => set.exercise_id === member.exercise_id),
    preFillSets: props.preFill[member.exercise_id] ?? [],
    extraSetNumbers: props.extraSetNumbers
      .filter((extra) => extra.exerciseId === member.exercise_id)
      .map((extra) => extra.setNumber),
    skippedTemplateSets: props.skippedTemplateSets,
  }),
})))

const rounds = computed(() => {
  const roundNumbers = [...new Set(
    rowsByMember.value.flatMap(({ rows }) => rows.map((row) => row.setNumber)),
  )].sort((a, b) => a - b)
  let ordinal = 0
  return roundNumbers.map((roundNumber) => {
    const items = rowsByMember.value.flatMap<RoundItem>(({ member, rows }) => (
      rows.flatMap((row) => row.setNumber === roundNumber ? [{ member, row }] : [])
    ))
    const isWarmup = items.length > 0 && items.every((item) => item.row.isWarmup)
    return {
      number: roundNumber,
      items,
      label: isWarmup ? t('workout.warmup_short') : String(++ordinal),
    }
  })
})

function memberLabel(member: ProgramExercise): string {
  return `${props.letter}${props.members.indexOf(member) + 1}`
}

function suggestionSetNumber(member: ProgramExercise): number | null {
  if (!workoutsStore.suggestions[member.exercise_id]) return null
  const entry = rowsByMember.value.find((candidate) => candidate.member.exercise_id === member.exercise_id)
  return entry?.rows.find((row) => !row.isWarmup && !row.loggedSet)?.setNumber ?? null
}

function findItem(sel: Selection | null): RoundItem | null {
  if (!sel) return null
  for (const round of rounds.value) {
    const item = round.items.find((it) => it.member.exercise_id === sel.exerciseId && it.row.setNumber === sel.setNumber)
    if (item) return item
  }
  return null
}

// The item in focus: a tapped one, otherwise the first set not yet logged,
// walking round by round.
const active = computed<RoundItem | null>(() => {
  const picked = findItem(selected.value)
  if (picked) return picked
  for (const round of rounds.value) {
    const open = round.items.find((item) => !item.row.loggedSet)
    if (open) return open
  }
  return null
})

const activeRoundIndex = computed(() => {
  if (!active.value) return -1
  return rounds.value.findIndex((round) => round.number === active.value!.row.setNumber)
})
const activeRound = computed(() => rounds.value[activeRoundIndex.value] ?? null)

// The coach's proposal applies to the member's next open set only.
const coachOverride = computed(() => {
  const item = active.value
  if (!item || item.row.loggedSet) return null
  const rows = rowsByMember.value.find((entry) => entry.member === item.member)?.rows ?? []
  if (item.row.setNumber !== firstOpenRow(rows)?.setNumber) return null
  return workoutsStore.draftOverrides[item.member.exercise_id] ?? null
})

const draftSource = computed<DraftSource | null>(() => active.value && {
  exerciseId: active.value.member.exercise_id,
  row: active.value.row,
  suggestion: workoutsStore.suggestions[active.value.member.exercise_id] ?? null,
  showSuggestion: active.value.row.setNumber === suggestionSetNumber(active.value.member),
  override: coachOverride.value,
})

const draft = useSetDraft(draftSource)
const isEditing = computed(() => active.value?.row.loggedSet != null)
const recommendation = computed(() =>
  recommendationFor(draftSource.value, active.value?.member.exercise?.is_assisted ?? false, t),
)

const muscleGroups = computed(() => [...new Set(
  props.members.flatMap((member) => member.exercise ? [t('muscle_groups.' + member.exercise.muscle_group)] : []),
)].join(' / '))

const secondary = computed<'delete' | 'skip' | 'remove' | null>(() => {
  const row = active.value?.row
  if (!row) return null
  if (row.loggedSet) return 'delete'
  return row.isExtra ? 'remove' : 'skip'
})

// Items of the active round other than the active one that still need logging.
const remainingInRound = computed(() => (activeRound.value?.items ?? []).filter(
  (item) => item !== active.value && !item.row.loggedSet,
))

const recordLabel = computed(() => {
  if (!active.value) return ''
  if (isEditing.value) return t('workout.save_set')
  const label = memberLabel(active.value.member)
  const next = remainingInRound.value[0]
  return next
    ? t('workout.log_member_next', { label, next: memberLabel(next.member) })
    : t('workout.log_member_rest', { label })
})

function fmt(weight: number | null | undefined, reps: number | null | undefined): string {
  return `${weight ?? '—'}×${reps ?? '—'}`
}

function plannedText(row: SetRowData): string {
  return fmt(
    row.preFillSet?.weight_kg ?? row.templateSet?.target_weight_kg,
    row.preFillSet?.reps ?? row.templateSet?.target_reps,
  )
}

function cellText(item: RoundItem): string {
  if (item === active.value) return fmt(draft.weight.value, draft.reps.value)
  const { loggedSet } = item.row
  return loggedSet ? fmt(loggedSet.weight_kg, loggedSet.reps) : plannedText(item.row)
}

// One-line summary for a member that is not the active card.
function collapsedSummary(member: ProgramExercise): string {
  const rows = rowsByMember.value.find((entry) => entry.member === member)?.rows ?? []
  const done = rows.filter((row) => row.loggedSet).map((row) => fmt(row.loggedSet!.weight_kg, row.loggedSet!.reps))
  const next = activeRound.value?.items.find((item) => item.member === member && !item.row.loggedSet)
  const parts = [...done]
  if (next) parts.push(t('workout.next_up', { value: plannedText(next.row) }))
  return parts.join(' · ')
}

function cellItem(round: { items: RoundItem[] }, member: ProgramExercise): RoundItem | undefined {
  return round.items.find((it) => it.member === member)
}

function memberItem(member: ProgramExercise): RoundItem | null {
  return activeRound.value?.items.find((item) => item.member === member) ?? null
}

function select(item: RoundItem) {
  selected.value = { exerciseId: item.member.exercise_id, setNumber: item.row.setNumber }
}

async function handleRecord() {
  const item = active.value
  if (!item || submitting.value) return
  const { member, row } = item
  submitting.value = true
  try {
    if (row.loggedSet) {
      await workoutsStore.updateSet(row.loggedSet.id, {
        weight_kg: draft.weight.value,
        reps: draft.reps.value,
        rpe: draft.rpe.value,
      })
    } else {
      const round = activeRound.value!
      const group = props.members[0]?.superset_group ?? null
      const created = await workoutsStore.logSet({
        exercise_id: member.exercise_id,
        superset_group: group,
        set_number: row.setNumber,
        weight_kg: draft.weight.value,
        reps: draft.reps.value,
        is_warmup: row.isWarmup,
        rpe: row.showRpe ? draft.rpe.value : null,
      })
      // Rest starts only once the whole round is done, whatever order it was logged in.
      if (round.items.every((it) => it === item || it.row.loggedSet)) {
        emit('setLogged', { setId: created.id, exerciseId: member.exercise_id, supersetGroup: group })
      }
    }
    selected.value = null
  } catch {
    // error is set in store
  } finally {
    submitting.value = false
  }
}

function handleSecondary() {
  const item = active.value
  if (!item) return
  selected.value = null
  const { row, member } = item
  if (row.loggedSet) emit('deleteSet', row.loggedSet.id)
  else if (row.isExtra) emit('removeExtra', member.exercise_id, row.setNumber)
  else emit('removeTemplate', { exerciseId: member.exercise_id, setNumber: row.setNumber })
}
</script>

<template>
  <div data-testid="superset-card" class="flex-1 flex flex-col">
    <div class="flex items-center gap-2">
      <span class="px-2 py-0.5 rounded-md bg-tx text-bg text-xs font-bold">
        {{ t('workout.superset_tag', { letter }) }}
      </span>
      <span v-if="activeRound" class="text-xs text-mu">
        {{ t('workout.round_of', { n: activeRoundIndex + 1, total: rounds.length }) }} · {{ muscleGroups }}
      </span>
      <span v-else class="text-xs font-medium text-ok">✓ {{ t('workout.all_done') }}</span>
    </div>

    <!-- Coach advice that outlived the rest -->
    <slot name="coach" />

    <!-- Members: finished/other ones collapsed, the active one expanded -->
    <div class="mt-3">
      <template v-for="(member, memberIndex) in members" :key="member.exercise_id">
        <div v-if="memberIndex > 0" class="ml-9 h-3 border-l-2 border-dashed border-s3" />
        <div
          v-if="active && active.member === member"
          :data-testid="`superset-member-${member.exercise_id}`"
          data-active="true"
          class="rounded-2xl bg-s1 border-2 border-acc p-4"
        >
          <div class="flex items-center gap-3">
            <span class="w-8 h-8 shrink-0 rounded-full bg-acc text-black flex items-center justify-center text-xs font-bold">
              {{ memberLabel(member) }}
            </span>
            <div class="flex-1 min-w-0">
              <div class="font-bold text-tx truncate">{{ displayName(member.exercise!) }}</div>
              <div class="text-[11px] text-mu">
                {{ t('workout.set_n_of', { n: activeRoundIndex + 1, total: rounds.length }) }}
                <template v-if="active.row.preFillSet"> · {{ t('workout.last_time_full', { sets: fmt(active.row.preFillSet.weight_kg, active.row.preFillSet.reps) }) }}</template>
              </div>
            </div>
            <button
              v-if="member.exercise?.gif_url"
              data-testid="how-to-btn"
              type="button"
              class="w-11 h-11 shrink-0 rounded-full flex items-center justify-center transition-colors"
              :class="gifFor === member.exercise_id ? 'text-acct bg-acc/15' : 'bg-s2 text-mu hover:text-tx'"
              :aria-pressed="gifFor === member.exercise_id"
              :title="t('exercises.how_to')"
              :aria-label="t('exercises.how_to')"
              @click="gifFor = gifFor === member.exercise_id ? null : member.exercise_id"
            >
              <svg class="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2"
                  d="M14.752 11.168l-3.197-2.132A1 1 0 0010 9.87v4.263a1 1 0 001.555.832l3.197-2.132a1 1 0 000-1.664z" />
                <circle cx="12" cy="12" r="9" stroke-width="2" />
              </svg>
            </button>
          </div>
          <img
            v-if="gifFor === member.exercise_id && member.exercise?.gif_url"
            data-testid="how-to-gif"
            :src="member.exercise.gif_url"
            :alt="displayName(member.exercise)"
            class="mt-3 w-full max-w-xs mx-auto rounded-lg block"
            @error="gifFor = null"
          />
          <div class="mt-3">
            <SetEntry
              v-model:weight="draft.weight.value"
              v-model:reps="draft.reps.value"
              v-model:rpe="draft.rpe.value"
              :show-rpe="active.row.showRpe"
              :recommendation="recommendation"
              :target-reps="active.row.templateSet?.target_reps ?? null"
              :secondary="secondary"
              @secondary="handleSecondary"
            />
          </div>
        </div>
        <button
          v-else
          type="button"
          :data-testid="`superset-member-${member.exercise_id}`"
          :disabled="!memberItem(member)"
          class="w-full text-left rounded-2xl bg-s1 border border-line px-4 py-3 flex items-center gap-3 min-h-[44px]"
          @click="memberItem(member) && select(memberItem(member)!)"
        >
          <span
            class="w-8 h-8 shrink-0 rounded-full flex items-center justify-center text-xs font-bold"
            :class="memberItem(member)?.row.loggedSet ? 'bg-ok/15 text-ok' : 'bg-s2 text-mu'"
          >
            {{ memberLabel(member) }}
          </span>
          <div class="flex-1 min-w-0">
            <div class="font-semibold text-sm text-tx truncate">{{ displayName(member.exercise!) }}</div>
            <div class="text-[11px] text-mu truncate">{{ collapsedSummary(member) }}</div>
          </div>
        </button>
      </template>
    </div>

    <!-- Round grid -->
    <div data-no-swipe class="mt-3 rounded-2xl bg-s1 border border-line p-3 text-xs tabular-nums overflow-x-auto">
      <div class="grid gap-y-1 text-center items-center" :style="{ gridTemplateColumns: `34px repeat(${rounds.length}, minmax(52px, 1fr))` }">
        <span />
        <span
          v-for="round in rounds"
          :key="round.number"
          :data-testid="`superset-round-${round.number}`"
          class="text-mu"
        >{{ round.label }}</span>
        <template v-for="member in members" :key="member.exercise_id">
          <span class="text-left font-bold text-tx">{{ memberLabel(member) }}</span>
          <template v-for="round in rounds" :key="round.number">
            <button
              v-if="cellItem(round, member)"
              type="button"
              :data-testid="`superset-cell-${member.exercise_id}-${round.number}`"
              class="min-h-[44px] rounded flex items-center justify-center gap-0.5"
              :class="[
                cellItem(round, member) === active ? 'bg-acc/30 font-bold text-tx'
                  : cellItem(round, member)!.row.loggedSet ? 'text-ok' : 'text-mu',
              ]"
              @click="select(cellItem(round, member)!)"
            >
              {{ cellText(cellItem(round, member)!) }}
              <span
                v-if="setProgress(cellItem(round, member)!.row, member.exercise?.is_assisted ?? false) === 'up'"
                data-testid="progress-up"
                class="text-ok"
              >▲</span>
              <span
                v-else-if="setProgress(cellItem(round, member)!.row, member.exercise?.is_assisted ?? false) === 'down'"
                data-testid="progress-down"
                class="text-danger"
              >▼</span>
            </button>
            <span v-else class="text-mu/50">—</span>
          </template>
        </template>
      </div>
    </div>

    <div class="mt-1 flex flex-wrap gap-x-2">
      <button
        v-for="member in members"
        :key="member.exercise_id"
        type="button"
        :data-testid="`add-set-${member.exercise_id}`"
        class="h-11 px-2 text-sm text-acct font-medium rounded-xl hover:bg-acc/10 transition-colors"
        @click="emit('addSet', member.exercise_id)"
      >
        {{ t('workout.add_set') }} · {{ memberLabel(member) }}
      </button>
    </div>

    <!-- Sticky footer: primary action + block navigation -->
    <div class="sticky bottom-[var(--tabbar-h)] mt-auto pt-2 pb-1 bg-bg">
      <button
        v-if="active"
        type="button"
        data-testid="record-btn"
        :disabled="submitting"
        class="h-12 w-full rounded-2xl bg-acc text-black font-bold text-lg flex items-center justify-center disabled:opacity-60"
        @click="handleRecord"
      >
        ✓ {{ recordLabel }}
      </button>
      <slot name="nav" />
    </div>
  </div>
</template>
