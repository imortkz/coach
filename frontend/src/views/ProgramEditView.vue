<script setup lang="ts">
import { ref, onMounted, computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { useProgramsStore } from '@/stores/programs'
import { useExercisesStore } from '@/stores/exercises'
import { useDisplayName } from '@/composables/useDisplayName'
import type { Exercise } from '@/types'
import type { ProgramCreatePayload } from '@/stores/programs'

const route = useRoute()
const router = useRouter()
const { t } = useI18n()
const { displayName } = useDisplayName()
const programsStore = useProgramsStore()
const exercisesStore = useExercisesStore()

const isEditMode = computed(() => !!route.params.id)
// route.params.id is the UUID string from the URL — keep it as-is.
// Casting to Number() turns the UUID into NaN, which is what the
// previous version did and is the root cause of issue #20.
const programId = computed(() => String(route.params.id))

// Form state
const programName = ref('')
const restTimerDisabled = ref(false)
const exercises = ref<BuilderExercise[]>([])
const saving = ref(false)
const loadingProgram = ref(false)
const formError = ref<string | null>(null)

// Exercise picker state
const showPicker = ref(false)
const searchQuery = ref('')
const pickerMode = ref<'single' | 'superset'>('single')
const selectedSupersetIds = ref(new Set<string>())

interface BuilderSet {
  target_reps: number
  target_weight_kg: number | null
  is_warmup: boolean
}

// Carry the full Exercise object so displayName() stays reactive when the
// user toggles language mid-session. exercise_name as a plain string would
// freeze at the moment of addExercise(); see M007-ROADMAP.md S02.
interface BuilderExercise {
  exercise: Exercise
  superset_group: string | null
  sets: BuilderSet[]
}

interface ExerciseBlock {
  key: string
  group: string | null
  items: Array<{ ex: BuilderExercise; exIdx: number }>
}

const exerciseBlocks = computed<ExerciseBlock[]>(() => {
  const result: ExerciseBlock[] = []
  const grouped = new Map<string, ExerciseBlock>()
  exercises.value.forEach((ex, exIdx) => {
    if (ex.superset_group === null) {
      result.push({ key: `exercise:${exIdx}`, group: null, items: [{ ex, exIdx }] })
      return
    }
    let block = grouped.get(ex.superset_group)
    if (!block) {
      block = { key: `superset:${ex.superset_group}`, group: ex.superset_group, items: [] }
      grouped.set(ex.superset_group, block)
      result.push(block)
    }
    block.items.push({ ex, exIdx })
  })
  return result
})

const filteredExercises = computed(() => {
  if (!searchQuery.value.trim()) return exercisesStore.exercises
  const q = searchQuery.value.toLowerCase()
  // Search both English and Russian names so the picker works regardless
  // of the active locale.
  return exercisesStore.exercises.filter((ex: Exercise) =>
    ex.name.toLowerCase().includes(q) ||
    (ex.name_ru?.toLowerCase().includes(q) ?? false)
  )
})

function defaultSets(): BuilderSet[] {
  return [
    { target_reps: 10, target_weight_kg: null, is_warmup: false },
    { target_reps: 10, target_weight_kg: null, is_warmup: false },
    { target_reps: 10, target_weight_kg: null, is_warmup: false },
  ]
}

function addExercise(ex: Exercise) {
  exercises.value.push({
    exercise: ex,
    superset_group: null,
    sets: defaultSets(),
  })
  closePicker()
}

function openPicker(mode: 'single' | 'superset') {
  pickerMode.value = mode
  selectedSupersetIds.value = new Set<string>()
  showPicker.value = true
}

function closePicker() {
  showPicker.value = false
  searchQuery.value = ''
  selectedSupersetIds.value = new Set<string>()
}

function toggleSupersetSelection(exerciseId: string) {
  const selected = new Set(selectedSupersetIds.value)
  if (selected.has(exerciseId)) selected.delete(exerciseId)
  else selected.add(exerciseId)
  selectedSupersetIds.value = selected
}

function addSuperset() {
  if (selectedSupersetIds.value.size < 2) return
  const group = crypto.randomUUID()
  for (const exerciseId of selectedSupersetIds.value) {
    const exercise = exercisesStore.exercises.find((candidate) => candidate.id === exerciseId)
    if (exercise) {
      exercises.value.push({ exercise, superset_group: group, sets: defaultSets() })
    }
  }
  closePicker()
}

function removeExercise(index: number) {
  exercises.value.splice(index, 1)
}

function removeSupersetGroup(group: string) {
  exercises.value = exercises.value.filter((exercise) => exercise.superset_group !== group)
}

function blockExercises(blocks: ExerciseBlock[]): BuilderExercise[] {
  return blocks.flatMap((block) => block.items.map(({ ex }) => ex))
}

function moveBlock(index: number, direction: -1 | 1) {
  const target = index + direction
  if (target < 0 || target >= exerciseBlocks.value.length) return
  const blocks = [...exerciseBlocks.value]
  const [block] = blocks.splice(index, 1)
  blocks.splice(target, 0, block)
  exercises.value = blockExercises(blocks)
}

// Merge two neighbouring blocks into one superset. Members must have equal set
// counts, so shorter ones are padded by repeating their last set; the user is told.
const linkNotice = ref<string | null>(null)

function linkBlocks(blockIndex: number) {
  const blocks = exerciseBlocks.value
  const first = blocks[blockIndex]
  const second = blocks[blockIndex + 1]
  if (!first || !second) return
  const group = first.group ?? second.group ?? crypto.randomUUID()
  const members = [...first.items, ...second.items].map(({ ex }) => ex)
  const target = Math.max(...members.map((member) => member.sets.length))
  let aligned = false
  for (const member of members) {
    member.superset_group = group
    while (member.sets.length < target) {
      const last = member.sets[member.sets.length - 1]
      member.sets.push(last ? { ...last } : { target_reps: 10, target_weight_kg: null, is_warmup: false })
      aligned = true
    }
  }
  exercises.value = blockExercises(blocks)
  linkNotice.value = aligned ? t('programs.link_aligned', { n: target }) : null
}

function unlinkBlock(blockIndex: number) {
  const block = exerciseBlocks.value[blockIndex]
  if (!block) return
  for (const { ex } of block.items) ex.superset_group = null
  linkNotice.value = null
}

// A1/A2, B1/B2 for superset members; plain 1, 2, 3 for single exercises.
function blockLabel(blockIndex: number, itemIndex: number): string {
  const block = exerciseBlocks.value[blockIndex]
  if (block.group === null) {
    return String(exerciseBlocks.value.slice(0, blockIndex + 1).filter((candidate) => candidate.group === null).length)
  }
  const letterIndex = exerciseBlocks.value.slice(0, blockIndex).filter((candidate) => candidate.group !== null).length
  return `${String.fromCharCode(65 + (letterIndex % 26))}${itemIndex + 1}`
}

function addSet(exerciseIndex: number) {
  const group = exercises.value[exerciseIndex].superset_group
  const members = group === null
    ? [exercises.value[exerciseIndex]]
    : exercises.value.filter((exercise) => exercise.superset_group === group)
  for (const member of members) {
    member.sets.push({ target_reps: 10, target_weight_kg: null, is_warmup: false })
  }
}

function removeSet(exerciseIndex: number, setIndex: number) {
  const group = exercises.value[exerciseIndex].superset_group
  const members = group === null
    ? [exercises.value[exerciseIndex]]
    : exercises.value.filter((exercise) => exercise.superset_group === group)
  for (const member of members) member.sets.splice(setIndex, 1)
}

function validate(): string | null {
  if (!programName.value.trim()) return t('programs.name_required')
  if (exercises.value.length === 0) return t('programs.add_at_least_one_exercise')
  for (let i = 0; i < exercises.value.length; i++) {
    if (exercises.value[i].sets.length === 0) {
      return t('programs.needs_at_least_one_set', { name: displayName(exercises.value[i].exercise) })
    }
  }
  return null
}

function buildPayload(): ProgramCreatePayload {
  return {
    name: programName.value.trim(),
    rest_timer_disabled: restTimerDisabled.value,
    exercises: blockExercises(exerciseBlocks.value).map((ex, i) => ({
      exercise_id: ex.exercise.id,
      superset_group: ex.superset_group,
      order: i + 1,
      sets: ex.sets.map((s, si) => ({
        set_number: si + 1,
        target_reps: s.target_reps,
        target_weight_kg: s.target_weight_kg,
        is_warmup: s.is_warmup,
      })),
    })),
  }
}

async function handleSave() {
  const validationError = validate()
  if (validationError) {
    formError.value = validationError
    return
  }
  formError.value = null
  saving.value = true
  try {
    const payload = buildPayload()
    if (isEditMode.value) {
      await programsStore.updateProgram(programId.value, payload)
    } else {
      await programsStore.createProgram(payload)
    }
    router.push('/programs')
  } catch (e) {
    formError.value = e instanceof Error ? e.message : t('programs.failed_save')
  } finally {
    saving.value = false
  }
}

// Edit-mode hydration falls back to a synthetic Exercise stub when the
// referenced exercise has been deleted from the master list — keeps the
// editor functional and identifies the gap to the user.
function syntheticExercise(id: string): Exercise {
  return {
    id,
    name: `Exercise #${id}`,
    muscle_group: '',
    equipment: '',
    is_custom: false,
    is_assisted: false,
    name_ru: null,
    gif_url: null,
  }
}

onMounted(async () => {
  // Fetch all exercises for the picker
  await exercisesStore.fetchExercises()

  // If edit mode, load existing program
  if (isEditMode.value) {
    loadingProgram.value = true
    try {
      const program = await programsStore.fetchProgram(programId.value)
      programName.value = program.name
      restTimerDisabled.value = program.rest_timer_disabled ?? false
      exercises.value = program.exercises
        .sort((a, b) => a.order - b.order)
        .map((pe) => ({
          exercise: pe.exercise ?? syntheticExercise(pe.exercise_id),
          superset_group: pe.superset_group ?? null,
          sets: pe.sets
            .sort((a, b) => a.set_number - b.set_number)
            .map((s) => ({
              target_reps: s.target_reps,
              target_weight_kg: s.target_weight_kg,
              is_warmup: s.is_warmup,
            })),
        }))
    } catch (e) {
      formError.value = e instanceof Error ? e.message : t('programs.failed_load')
    } finally {
      loadingProgram.value = false
    }
  }
})
</script>

<template>
  <div>
    <h1 class="text-2xl font-bold text-tx mb-6">
      {{ isEditMode ? t('programs.edit') : t('programs.new') }}
    </h1>

    <div v-if="loadingProgram" class="text-center py-12 text-mu">
      {{ t('programs.loading_one') }}
    </div>

    <div v-else>
      <!-- Error banner -->
      <div v-if="formError" class="mb-4 p-3 bg-danger/10 text-danger rounded-lg text-sm">
        {{ formError }}
      </div>

      <!-- Program name -->
      <div class="mb-6">
        <label class="block text-sm font-medium text-tx mb-1">{{ t('programs.name_label') }}</label>
        <input
          v-model="programName"
          type="text"
          :placeholder="t('programs.name_placeholder')"
          class="w-full px-3 py-2 border border-line rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-acc focus:border-acc"
        />
      </div>

      <!-- Rest timer toggle -->
      <label class="flex items-center gap-2 mb-6 cursor-pointer">
        <input v-model="restTimerDisabled" type="checkbox"
          class="rounded border-line text-acct focus:ring-acc" />
        <span class="text-sm text-tx">{{ t('programs.disable_rest_timer') }}</span>
      </label>

      <!-- Exercise list -->
      <div class="mb-6">
        <h2 class="text-sm font-medium text-tx mb-3">{{ t('programs.exercises_section') }}</h2>

        <div v-if="exercises.length === 0" class="text-center py-8 text-mu text-sm border border-dashed border-line rounded-lg">
          {{ t('programs.no_exercises_added') }}
        </div>

        <div v-else>
          <p
            v-if="linkNotice"
            data-testid="link-notice"
            class="mb-3 p-3 bg-warn/10 text-warn rounded-lg text-sm"
          >
            {{ linkNotice }}
          </p>
          <template v-for="(block, blockIdx) in exerciseBlocks" :key="block.key">
          <div
            :data-testid="block.group ? 'superset-block' : 'exercise-block'"
            :class="block.group ? 'flex' : ''"
          >
            <!-- Bracket joining the members of a superset -->
            <div
              v-if="block.group"
              data-testid="superset-bracket"
              class="w-3 mr-2 my-4 shrink-0 border-l-[3px] border-y-[3px] border-tx rounded-l-md"
            />
            <div :class="block.group ? 'flex-1 min-w-0 space-y-2' : 'space-y-2'">
            <div v-if="block.group" class="flex items-center justify-between px-2 py-1">
              <span class="text-xs font-semibold uppercase tracking-wide text-acct">
                {{ t('programs.superset_label') }}
              </span>
              <div class="flex items-center gap-1">
                <button
                  data-testid="block-up"
                  @click="moveBlock(blockIdx, -1)"
                  :disabled="blockIdx === 0"
                  class="p-1.5 text-mu hover:text-tx disabled:opacity-30 disabled:cursor-not-allowed"
                  :title="t('programs.move_up')"
                >
                  <svg xmlns="http://www.w3.org/2000/svg" class="h-4 w-4" viewBox="0 0 20 20" fill="currentColor">
                    <path fill-rule="evenodd" d="M14.707 12.707a1 1 0 01-1.414 0L10 9.414l-3.293 3.293a1 1 0 01-1.414-1.414l4-4a1 1 0 011.414 0l4 4a1 1 0 010 1.414z" clip-rule="evenodd" />
                  </svg>
                </button>
                <button
                  data-testid="block-down"
                  @click="moveBlock(blockIdx, 1)"
                  :disabled="blockIdx === exerciseBlocks.length - 1"
                  class="p-1.5 text-mu hover:text-tx disabled:opacity-30 disabled:cursor-not-allowed"
                  :title="t('programs.move_down')"
                >
                  <svg xmlns="http://www.w3.org/2000/svg" class="h-4 w-4" viewBox="0 0 20 20" fill="currentColor">
                    <path fill-rule="evenodd" d="M5.293 7.293a1 1 0 011.414 0L10 10.586l3.293-3.293a1 1 0 111.414 1.414l-4 4a1 1 0 01-1.414 0l-4-4a1 1 0 010-1.414z" clip-rule="evenodd" />
                  </svg>
                </button>
                <button
                  class="text-xs font-medium text-danger hover:text-danger"
                  :title="t('programs.remove_exercise_title')"
                  @click="removeSupersetGroup(block.group)"
                >
                  {{ t('programs.delete') }}
                </button>
              </div>
            </div>
            <template v-for="({ ex, exIdx }, itemIdx) in block.items" :key="exIdx">
            <div v-if="block.group && itemIdx === 1" class="flex justify-center">
              <button
                type="button"
                data-testid="unlink-block"
                class="min-h-[44px] text-[11px] px-3 rounded-full text-bg bg-tx font-semibold"
                @click="unlinkBlock(blockIdx)"
              >
                {{ t('programs.in_pair') }}
              </button>
            </div>
            <div class="border border-line rounded-lg overflow-hidden">
            <!-- Exercise header -->
            <div class="flex items-center justify-between px-4 py-3 bg-s2">
              <div>
                <span
                  data-testid="block-label"
                  class="inline-block w-7 text-xs font-bold"
                  :class="block.group ? 'text-tx' : 'text-mu'"
                >{{ blockLabel(blockIdx, itemIdx) }}</span>
                <span class="font-medium text-tx text-sm">{{ displayName(ex.exercise) }}</span>
                <span v-if="ex.exercise.equipment" class="ml-2 text-xs px-2 py-0.5 bg-s3 text-mu rounded-full">
                  {{ ex.exercise.equipment }}
                </span>
              </div>
              <div v-if="!block.group" class="flex items-center gap-1">
                <button
                  data-testid="block-up"
                  @click="moveBlock(blockIdx, -1)"
                  :disabled="blockIdx === 0"
                  class="p-1.5 text-mu hover:text-tx disabled:opacity-30 disabled:cursor-not-allowed"
                  :title="t('programs.move_up')"
                >
                  <svg xmlns="http://www.w3.org/2000/svg" class="h-4 w-4" viewBox="0 0 20 20" fill="currentColor">
                    <path fill-rule="evenodd" d="M14.707 12.707a1 1 0 01-1.414 0L10 9.414l-3.293 3.293a1 1 0 01-1.414-1.414l4-4a1 1 0 011.414 0l4 4a1 1 0 010 1.414z" clip-rule="evenodd" />
                  </svg>
                </button>
                <button
                  data-testid="block-down"
                  @click="moveBlock(blockIdx, 1)"
                  :disabled="blockIdx === exerciseBlocks.length - 1"
                  class="p-1.5 text-mu hover:text-tx disabled:opacity-30 disabled:cursor-not-allowed"
                  :title="t('programs.move_down')"
                >
                  <svg xmlns="http://www.w3.org/2000/svg" class="h-4 w-4" viewBox="0 0 20 20" fill="currentColor">
                    <path fill-rule="evenodd" d="M5.293 7.293a1 1 0 011.414 0L10 10.586l3.293-3.293a1 1 0 111.414 1.414l-4 4a1 1 0 01-1.414 0l-4-4a1 1 0 010-1.414z" clip-rule="evenodd" />
                  </svg>
                </button>
                <button
                  @click="removeExercise(exIdx)"
                  class="p-1.5 text-danger hover:text-danger ml-1"
                  :title="t('programs.remove_exercise_title')"
                >
                  <svg xmlns="http://www.w3.org/2000/svg" class="h-4 w-4" viewBox="0 0 20 20" fill="currentColor">
                    <path fill-rule="evenodd" d="M4.293 4.293a1 1 0 011.414 0L10 8.586l4.293-4.293a1 1 0 111.414 1.414L11.414 10l4.293 4.293a1 1 0 01-1.414 1.414L10 11.414l-4.293 4.293a1 1 0 01-1.414-1.414L8.586 10 4.293 5.707a1 1 0 010-1.414z" clip-rule="evenodd" />
                  </svg>
                </button>
              </div>
            </div>

            <!-- Sets -->
            <div class="px-4 py-3">
              <div class="space-y-2">
                <div
                  v-for="(set, setIdx) in ex.sets"
                  :key="setIdx"
                  class="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm"
                >
                  <span class="text-mu w-16 shrink-0 whitespace-nowrap">{{ t('programs.set_n', { n: setIdx + 1 }) }}</span>

                  <div class="flex items-center gap-1">
                    <input
                      v-model.number="set.target_reps"
                      type="number"
                      min="1"
                      class="w-16 px-2 py-1 border border-line rounded text-sm text-center focus:outline-none focus:ring-1 focus:ring-acc"
                    />
                    <span class="text-mu text-xs">{{ t('programs.reps') }}</span>
                  </div>

                  <div class="flex items-center gap-1">
                    <input
                      :value="set.target_weight_kg ?? ''"
                      @input="(e) => set.target_weight_kg = (e.target as HTMLInputElement).value === '' ? null : Number((e.target as HTMLInputElement).value)"
                      type="number"
                      min="0"
                      step="0.5"
                      placeholder="-"
                      class="w-20 px-2 py-1 border border-line rounded text-sm text-center focus:outline-none focus:ring-1 focus:ring-acc"
                    />
                    <span class="text-mu text-xs">{{ t('programs.kg') }}</span>
                  </div>

                  <label class="flex items-center gap-1 cursor-pointer">
                    <input
                      v-model="set.is_warmup"
                      type="checkbox"
                      class="rounded border-line text-acct focus:ring-acc"
                    />
                    <span class="text-mu text-xs">{{ t('programs.warmup') }}</span>
                  </label>

                  <button
                    @click="removeSet(exIdx, setIdx)"
                    class="p-1 text-mu hover:text-danger ml-auto"
                    :title="t('programs.remove_set_title')"
                  >
                    <svg xmlns="http://www.w3.org/2000/svg" class="h-3.5 w-3.5" viewBox="0 0 20 20" fill="currentColor">
                      <path fill-rule="evenodd" d="M4.293 4.293a1 1 0 011.414 0L10 8.586l4.293-4.293a1 1 0 111.414 1.414L11.414 10l4.293 4.293a1 1 0 01-1.414 1.414L10 11.414l-4.293 4.293a1 1 0 01-1.414-1.414L8.586 10 4.293 5.707a1 1 0 010-1.414z" clip-rule="evenodd" />
                    </svg>
                  </button>
                </div>
              </div>

              <button
                @click="addSet(exIdx)"
                class="mt-2 text-xs text-acct hover:text-tx font-medium"
              >
                + {{ t('programs.add_set') }}
              </button>
            </div>
          </div>
          </template>
            </div>
          </div>
          <div v-if="blockIdx < exerciseBlocks.length - 1" class="flex justify-center py-1.5">
            <button
              type="button"
              data-testid="link-blocks"
              class="min-h-[44px] text-[11px] px-3 rounded-full border border-dashed border-mu/50 text-mu hover:text-tx"
              @click="linkBlocks(blockIdx)"
            >
              {{ t('programs.link_pair') }}
            </button>
          </div>
          </template>
        </div>

        <!-- Exercise / superset picker -->
        <div class="mt-4">
          <div v-if="!showPicker" class="grid grid-cols-2 gap-2">
            <button
              @click="openPicker('single')"
              class="py-2.5 border-2 border-dashed border-line rounded-lg text-sm text-mu hover:border-acc hover:text-tx transition-colors"
            >
              + {{ t('programs.add_exercise') }}
            </button>
            <button
              @click="openPicker('superset')"
              class="py-2.5 border-2 border-dashed border-acc rounded-lg text-sm text-acct hover:border-acc hover:text-tx transition-colors"
            >
              + {{ t('programs.add_superset') }}
            </button>
          </div>

          <div v-else class="border border-line rounded-lg p-3">
            <div class="flex items-center gap-2 mb-2">
              <input
                :value="searchQuery"
                @input="searchQuery = ($event.target as HTMLInputElement).value"
                type="text"
                :placeholder="t('exercises.search_placeholder')"
                class="flex-1 px-3 py-2 border border-line rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-acc focus:border-acc"
                ref="searchInput"
              />
              <button
                @click="closePicker"
                class="px-3 py-2 text-sm text-mu hover:text-tx"
              >
                {{ t('programs.cancel') }}
              </button>
            </div>

            <div class="max-h-48 overflow-y-auto">
              <div v-if="filteredExercises.length === 0" class="py-3 text-center text-mu text-sm">
                {{ t('exercises.empty_title') }}
              </div>
              <button
                v-for="ex in filteredExercises"
                :key="ex.id"
                @click="pickerMode === 'single' ? addExercise(ex) : toggleSupersetSelection(ex.id)"
                class="w-full text-left px-3 py-2 text-sm hover:bg-acc/10 rounded transition-colors flex items-center justify-between"
              >
                <span class="flex items-center gap-2 text-tx">
                  <input
                    v-if="pickerMode === 'superset'"
                    type="checkbox"
                    :checked="selectedSupersetIds.has(ex.id)"
                    tabindex="-1"
                    class="rounded border-line text-acct pointer-events-none"
                  />
                  {{ displayName(ex) }}
                </span>
                <span class="text-xs text-mu">{{ ex.equipment }}</span>
              </button>
            </div>
            <button
              v-if="pickerMode === 'superset'"
              data-testid="confirm-superset"
              :disabled="selectedSupersetIds.size < 2"
              class="mt-3 w-full py-2 rounded-lg bg-acc text-black text-sm font-medium disabled:opacity-40 disabled:cursor-not-allowed"
              @click="addSuperset"
            >
              {{ t('programs.add_superset') }}
            </button>
          </div>
        </div>
      </div>

      <!-- Actions -->
      <div class="flex items-center gap-3">
        <button
          @click="handleSave"
          :disabled="saving"
          class="px-6 py-2.5 bg-acc text-black text-sm font-medium rounded-lg hover:opacity-90 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
        >
          {{ saving ? t('programs.saving') : t('programs.save') }}
        </button>
        <router-link
          to="/programs"
          class="px-6 py-2.5 text-mu text-sm font-medium border border-line rounded-lg hover:bg-s2 transition-colors"
        >
          {{ t('programs.cancel') }}
        </router-link>
      </div>
    </div>
  </div>
</template>
