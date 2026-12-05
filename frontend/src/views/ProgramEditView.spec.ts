import { describe, expect, it, beforeEach, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { createI18n } from 'vue-i18n'
import { createRouter, createMemoryHistory, type Router } from 'vue-router'

import ProgramEditView from '@/views/ProgramEditView.vue'
import { useProgramsStore } from '@/stores/programs'
import { useExercisesStore } from '@/stores/exercises'
import en from '@/locales/en'

// A real, well-formed UUID — the exact shape that broke prod (#20) when an
// older version coerced route.params.id via Number() into NaN, producing a
// request to /api/programs/NaN.
const PROGRAM_UUID = '3f2504e0-4f89-41d3-9a0c-0305e82c3301'

function makeRouter(): Router {
  return createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/programs', name: 'programs', component: { template: '<div />' } },
      { path: '/programs/new', name: 'program-new', component: ProgramEditView },
      { path: '/programs/:id/edit', name: 'program-edit', component: ProgramEditView },
    ],
  })
}

function makeI18n() {
  return createI18n({ legacy: false, locale: 'en', fallbackLocale: 'en', messages: { en } })
}

async function mountAtEditRoute(uuid: string) {
  const router = makeRouter()
  const i18n = makeI18n()
  router.push(`/programs/${uuid}/edit`)
  await router.isReady()

  const wrapper = mount(ProgramEditView, {
    global: { plugins: [router, i18n] },
  })
  return wrapper
}

async function mountAtNewRoute() {
  const router = makeRouter()
  router.push('/programs/new')
  await router.isReady()
  return mount(ProgramEditView, {
    global: { plugins: [router, makeI18n()] },
  })
}

function programExercise(exerciseId: string, order: number, supersetGroup: string | null) {
  return {
    exercise_id: exerciseId,
    order,
    superset_group: supersetGroup,
    exercise: {
      id: exerciseId,
      name: exerciseId,
      muscle_group: 'Test',
      equipment: '',
      is_custom: false,
      is_assisted: false,
      name_ru: null,
      gif_url: null,
    },
    sets: [{ set_number: 1, target_reps: 8, target_weight_kg: null, is_warmup: false }],
  }
}

async function mountReorderFixture(
  entries: Array<ReturnType<typeof programExercise>>,
) {
  const programsStore = useProgramsStore()
  const exercisesStore = useExercisesStore()
  vi.spyOn(exercisesStore, 'fetchExercises').mockResolvedValue(undefined as never)
  vi.spyOn(programsStore, 'fetchProgram').mockResolvedValue({
    id: PROGRAM_UUID,
    name: 'Ordered Program',
    exercises: entries,
  } as never)
  const updateProgram = vi.spyOn(programsStore, 'updateProgram').mockResolvedValue({} as never)
  const wrapper = await mountAtEditRoute(PROGRAM_UUID)
  await flushPromises()
  return { wrapper, updateProgram }
}

function renderedBlocks(wrapper: VueWrapper) {
  return wrapper.findAll('[data-testid="exercise-block"], [data-testid="superset-block"]')
}

function renderedExerciseNames(wrapper: VueWrapper) {
  return renderedBlocks(wrapper).flatMap((block) =>
    block.findAll('span.font-medium').map((name) => name.text()),
  )
}

async function saveProgram(wrapper: VueWrapper) {
  await wrapper.findAll('button').find((button) => button.text() === 'Save Program')!.trigger('click')
  await flushPromises()
}

describe('ProgramEditView — UUID id is kept as a string (issue #20)', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
  })

  it('fetches the program with the raw UUID string, never NaN or a number', async () => {
    // Stub the store boundary actions so nothing hits the network and we can
    // observe the argument the component hands to the store.
    const programsStore = useProgramsStore()
    const exercisesStore = useExercisesStore()
    const fetchProgram = vi
      .spyOn(programsStore, 'fetchProgram')
      .mockResolvedValue({ id: PROGRAM_UUID, name: 'Push Day', exercises: [] } as never)
    vi.spyOn(exercisesStore, 'fetchExercises').mockResolvedValue(undefined as never)

    await mountAtEditRoute(PROGRAM_UUID)
    await flushPromises()

    expect(fetchProgram).toHaveBeenCalledTimes(1)
    const passedId = fetchProgram.mock.calls[0][0]
    expect(passedId).toBe(PROGRAM_UUID)
    expect(typeof passedId).toBe('string')
    expect(Number.isNaN(passedId as unknown as number)).toBe(false)
  })

  it('updates the program with the raw UUID string when the form is saved', async () => {
    const programsStore = useProgramsStore()
    const exercisesStore = useExercisesStore()
    vi.spyOn(programsStore, 'fetchProgram').mockResolvedValue({
      id: PROGRAM_UUID,
      name: 'Push Day',
      exercises: [],
    } as never)
    vi.spyOn(exercisesStore, 'fetchExercises').mockResolvedValue(undefined as never)
    const updateProgram = vi.spyOn(programsStore, 'updateProgram').mockResolvedValue({} as never)

    const wrapper = await mountAtEditRoute(PROGRAM_UUID)
    await flushPromises()

    // Provide a minimal valid form: a name + one exercise with its default sets.
    const programName = wrapper.find('input[type="text"]')
    await programName.setValue('Renamed Program')

    // Add one exercise straight through the public UI path. The picker reads
    // from the exercises store, so seed it.
    exercisesStore.exercises = [
      {
        id: '11111111-1111-1111-1111-111111111111',
        name: 'Bench Press',
        muscle_group: 'chest',
        equipment: 'barbell',
        is_custom: false,
        name_ru: null,
        gif_url: null,
      },
    ] as never
    const addExerciseBtn = wrapper.findAll('button').find((b) => b.text().includes('Add Exercise'))
    expect(addExerciseBtn).toBeDefined()
    await addExerciseBtn!.trigger('click') // open picker
    await flushPromises()
    // Click the exercise option in the picker list.
    const optionButtons = wrapper.findAll('button').filter((b) => b.text().includes('Bench Press'))
    await optionButtons[optionButtons.length - 1].trigger('click')
    await flushPromises()

    // Save (the action button reads "Save Program").
    const saveButton = wrapper.findAll('button').find((b) => b.text() === 'Save Program')
    expect(saveButton).toBeDefined()
    await saveButton!.trigger('click')
    await flushPromises()

    expect(updateProgram).toHaveBeenCalledTimes(1)
    const passedId = updateProgram.mock.calls[0][0]
    expect(passedId).toBe(PROGRAM_UUID)
    expect(typeof passedId).toBe('string')
  })

  it('deletes an entire superset without deleting an unrelated exercise', async () => {
    const programsStore = useProgramsStore()
    const exercisesStore = useExercisesStore()
    vi.spyOn(exercisesStore, 'fetchExercises').mockResolvedValue(undefined as never)
    vi.spyOn(programsStore, 'fetchProgram').mockResolvedValue({
      id: PROGRAM_UUID,
      name: 'Superset Day',
      exercises: [
        {
          exercise_id: 'bench',
          order: 1,
          superset_group: 'group-1',
          exercise: { id: 'bench', name: 'Bench', muscle_group: 'Chest', equipment: 'Barbell' },
          sets: [{ set_number: 1, target_reps: 8, target_weight_kg: 60, is_warmup: false }],
        },
        {
          exercise_id: 'row',
          order: 2,
          superset_group: 'group-1',
          exercise: { id: 'row', name: 'Row', muscle_group: 'Back', equipment: 'Barbell' },
          sets: [{ set_number: 1, target_reps: 8, target_weight_kg: 60, is_warmup: false }],
        },
        {
          exercise_id: 'squat',
          order: 3,
          superset_group: null,
          exercise: { id: 'squat', name: 'Squat', muscle_group: 'Legs', equipment: 'Barbell' },
          sets: [{ set_number: 1, target_reps: 5, target_weight_kg: 100, is_warmup: false }],
        },
      ],
    } as never)
    const updateProgram = vi.spyOn(programsStore, 'updateProgram').mockResolvedValue({} as never)

    const wrapper = await mountAtEditRoute(PROGRAM_UUID)
    await flushPromises()
    expect(wrapper.findAll('[data-testid="superset-block"]')).toHaveLength(1)

    const deleteButton = wrapper
      .find('[data-testid="superset-block"]')
      .findAll('button')
      .find((button) => button.text() === 'Delete')
    await deleteButton!.trigger('click')
    await wrapper.findAll('button').find((button) => button.text() === 'Save Program')!.trigger('click')
    await flushPromises()

    const payload = updateProgram.mock.calls[0][1]
    expect(payload.exercises).toHaveLength(1)
    expect(payload.exercises[0].exercise_id).toBe('squat')
    expect(payload.exercises[0].superset_group).toBeNull()
  })

  it('creates a superset with one shared opaque group and equal set counts', async () => {
    const programsStore = useProgramsStore()
    const exercisesStore = useExercisesStore()
    exercisesStore.exercises = [
      {
        id: 'bench', name: 'Bench', muscle_group: 'Chest', equipment: 'Barbell',
        is_custom: false, name_ru: null, gif_url: null,
      },
      {
        id: 'row', name: 'Row', muscle_group: 'Back', equipment: 'Barbell',
        is_custom: false, name_ru: null, gif_url: null,
      },
    ] as never
    vi.spyOn(exercisesStore, 'fetchExercises').mockResolvedValue(undefined as never)
    const createProgram = vi.spyOn(programsStore, 'createProgram').mockResolvedValue({} as never)

    const wrapper = await mountAtNewRoute()
    await wrapper.findAll('button').find((button) => button.text().includes('Superset'))!.trigger('click')
    await wrapper.findAll('button').find((button) => button.text().includes('Bench'))!.trigger('click')
    await wrapper.findAll('button').find((button) => button.text().includes('Row'))!.trigger('click')
    await wrapper.find('[data-testid="confirm-superset"]').trigger('click')
    expect(wrapper.findAll('[data-testid="superset-block"]')).toHaveLength(1)

    await wrapper.find('input[type="text"]').setValue('Superset Day')
    await wrapper.findAll('button').find((button) => button.text() === 'Save Program')!.trigger('click')
    await flushPromises()

    const exercises = createProgram.mock.calls[0][0].exercises
    expect(exercises).toHaveLength(2)
    expect(exercises[0].superset_group).toBeTruthy()
    expect(exercises[1].superset_group).toBe(exercises[0].superset_group)
    expect(exercises[0].sets).toHaveLength(exercises[1].sets.length)
  })
})

describe('ProgramEditView — superset block reordering', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
  })

  it('moves a standalone exercise above a whole superset in one press', async () => {
    const { wrapper, updateProgram } = await mountReorderFixture([
      programExercise('A', 1, 'group-1'),
      programExercise('B', 2, 'group-1'),
      programExercise('C', 3, null),
    ])

    await renderedBlocks(wrapper)[1].find('[data-testid="block-up"]').trigger('click')
    expect(renderedExerciseNames(wrapper)).toEqual(['C', 'A', 'B'])

    await saveProgram(wrapper)
    expect(updateProgram.mock.calls[0][1].exercises.map(({ exercise_id, order }) => (
      { exercise_id, order }
    ))).toEqual([
      { exercise_id: 'C', order: 1 },
      { exercise_id: 'A', order: 2 },
      { exercise_id: 'B', order: 3 },
    ])
  })

  it('moves a standalone exercise below a whole superset in one press', async () => {
    const { wrapper, updateProgram } = await mountReorderFixture([
      programExercise('C', 1, null),
      programExercise('A', 2, 'group-1'),
      programExercise('B', 3, 'group-1'),
    ])

    await renderedBlocks(wrapper)[0].find('[data-testid="block-down"]').trigger('click')
    expect(renderedExerciseNames(wrapper)).toEqual(['A', 'B', 'C'])

    await saveProgram(wrapper)
    expect(updateProgram.mock.calls[0][1].exercises.map(({ exercise_id, order }) => (
      { exercise_id, order }
    ))).toEqual([
      { exercise_id: 'A', order: 1 },
      { exercise_id: 'B', order: 2 },
      { exercise_id: 'C', order: 3 },
    ])
  })

  it('moves a superset block up and down without changing member order', async () => {
    const { wrapper, updateProgram } = await mountReorderFixture([
      programExercise('C', 1, null),
      programExercise('A', 2, 'group-1'),
      programExercise('B', 3, 'group-1'),
      programExercise('D', 4, null),
    ])

    await renderedBlocks(wrapper)[1].find('[data-testid="block-down"]').trigger('click')
    expect(renderedExerciseNames(wrapper)).toEqual(['C', 'D', 'A', 'B'])

    await renderedBlocks(wrapper)[2].find('[data-testid="block-up"]').trigger('click')
    expect(renderedExerciseNames(wrapper)).toEqual(['C', 'A', 'B', 'D'])

    await saveProgram(wrapper)
    expect(updateProgram.mock.calls[0][1].exercises.map(({ exercise_id }) => exercise_id))
      .toEqual(['C', 'A', 'B', 'D'])
  })

  it('disables movement past the first and last block for supersets', async () => {
    const { wrapper } = await mountReorderFixture([
      programExercise('A', 1, 'group-1'),
      programExercise('B', 2, 'group-1'),
      programExercise('C', 3, null),
      programExercise('D', 4, 'group-2'),
      programExercise('E', 5, 'group-2'),
    ])
    const blocks = renderedBlocks(wrapper)

    expect((blocks[0].find('[data-testid="block-up"]').element as HTMLButtonElement).disabled)
      .toBe(true)
    expect((blocks[0].find('[data-testid="block-down"]').element as HTMLButtonElement).disabled)
      .toBe(false)
    expect((blocks[2].find('[data-testid="block-up"]').element as HTMLButtonElement).disabled)
      .toBe(false)
    expect((blocks[2].find('[data-testid="block-down"]').element as HTMLButtonElement).disabled)
      .toBe(true)
  })

  it('keeps every superset contiguous after several mixed block moves', async () => {
    const { wrapper, updateProgram } = await mountReorderFixture([
      programExercise('A', 1, 'group-1'),
      programExercise('B', 2, 'group-1'),
      programExercise('C', 3, null),
      programExercise('D', 4, 'group-2'),
      programExercise('E', 5, 'group-2'),
      programExercise('F', 6, null),
    ])

    await renderedBlocks(wrapper)[1].find('[data-testid="block-up"]').trigger('click')
    await renderedBlocks(wrapper)[3].find('[data-testid="block-up"]').trigger('click')
    await renderedBlocks(wrapper)[1].find('[data-testid="block-down"]').trigger('click')
    await renderedBlocks(wrapper)[3].find('[data-testid="block-up"]').trigger('click')
    expect(renderedExerciseNames(wrapper)).toEqual(['C', 'F', 'D', 'E', 'A', 'B'])

    await saveProgram(wrapper)
    const exercises = updateProgram.mock.calls[0][1].exercises
    expect(exercises.map(({ order }) => order)).toEqual([1, 2, 3, 4, 5, 6])
    for (const group of ['group-1', 'group-2']) {
      const positions = exercises
        .map((exercise, index) => exercise.superset_group === group ? index : -1)
        .filter((index) => index !== -1)
      expect(positions).toEqual(
        Array.from({ length: positions.length }, (_, offset) => positions[0] + offset),
      )
    }
  })

  it('repairs a legacy split superset when a neighboring block moves', async () => {
    const { wrapper, updateProgram } = await mountReorderFixture([
      programExercise('A', 1, 'group-1'),
      programExercise('C', 2, null),
      programExercise('B', 3, 'group-1'),
      programExercise('D', 4, null),
    ])

    await renderedBlocks(wrapper)[1].find('[data-testid="block-up"]').trigger('click')
    expect(renderedExerciseNames(wrapper)).toEqual(['C', 'A', 'B', 'D'])

    await saveProgram(wrapper)
    expect(updateProgram.mock.calls[0][1].exercises.map(({ exercise_id, order }) => (
      { exercise_id, order }
    ))).toEqual([
      { exercise_id: 'C', order: 1 },
      { exercise_id: 'A', order: 2 },
      { exercise_id: 'B', order: 3 },
      { exercise_id: 'D', order: 4 },
    ])
  })

  it('shows only block-level move and delete controls for superset members', async () => {
    const { wrapper } = await mountReorderFixture([
      programExercise('A', 1, 'group-1'),
      programExercise('B', 2, 'group-1'),
      programExercise('C', 3, null),
    ])
    const superset = wrapper.find('[data-testid="superset-block"]')

    expect(superset.findAll('[data-testid="block-up"]')).toHaveLength(1)
    expect(superset.findAll('[data-testid="block-down"]')).toHaveLength(1)
    expect(superset.findAll('button[title="Remove exercise"]')).toHaveLength(1)
    expect(superset.findAll('button[title="Remove exercise"]')[0].text()).toBe('Delete')
  })
})

describe('ProgramEditView — link and unlink supersets', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
  })

  function withSets(entry: ReturnType<typeof programExercise>, count: number): ReturnType<typeof programExercise> {
    return {
      ...entry,
      sets: Array.from({ length: count }, (_, i) => ({
        set_number: i + 1, target_reps: 8 + i, target_weight_kg: 10 * (i + 1), is_warmup: false,
      })) as never,
    }
  }

  it('offers a link control between every pair of neighbouring blocks only', async () => {
    const { wrapper } = await mountReorderFixture([
      programExercise('A', 1, null), programExercise('B', 2, null), programExercise('C', 3, 'g'), programExercise('D', 4, 'g'),
    ])
    expect(wrapper.findAll('[data-testid="link-blocks"]')).toHaveLength(2)
    expect(wrapper.findAll('[data-testid="unlink-block"]')).toHaveLength(1)
  })

  it('links two single exercises into one superset under a shared group', async () => {
    const { wrapper, updateProgram } = await mountReorderFixture([
      programExercise('A', 1, null), programExercise('B', 2, null), programExercise('C', 3, null),
    ])
    await wrapper.findAll('[data-testid="link-blocks"]')[0].trigger('click')

    expect(wrapper.findAll('[data-testid="superset-block"]')).toHaveLength(1)
    expect(wrapper.findAll('[data-testid="exercise-block"]')).toHaveLength(1)
    expect(wrapper.findAll('[data-testid="block-label"]').map((label) => label.text())).toEqual(['A1', 'A2', '1'])
    expect(wrapper.find('[data-testid="link-notice"]').exists()).toBe(false)

    await saveProgram(wrapper)
    const payload = updateProgram.mock.calls[0][1]
    expect(payload.exercises.map((e) => e.exercise_id)).toEqual(['A', 'B', 'C'])
    expect(payload.exercises[0].superset_group).toBeTruthy()
    expect(payload.exercises[1].superset_group).toBe(payload.exercises[0].superset_group)
    expect(payload.exercises[2].superset_group).toBeNull()
  })

  it('aligns unequal set counts to the larger one by repeating the last set, and tells the user', async () => {
    const { wrapper, updateProgram } = await mountReorderFixture([
      withSets(programExercise('A', 1, null), 3), withSets(programExercise('B', 2, null), 1),
    ])
    await wrapper.find('[data-testid="link-blocks"]').trigger('click')

    expect(wrapper.find('[data-testid="link-notice"]').text()).toContain('3')
    await saveProgram(wrapper)
    const [a, b] = updateProgram.mock.calls[0][1].exercises
    expect(a.sets).toHaveLength(3)
    expect(b.sets).toHaveLength(3)
    // B had one set (8 × 10 kg): the padding repeats it.
    expect(b.sets.map((s) => [s.target_reps, s.target_weight_kg])).toEqual([[8, 10], [8, 10], [8, 10]])
    // A is untouched.
    expect(a.sets.map((s) => s.target_reps)).toEqual([8, 9, 10])
  })

  it('links a single exercise into an existing superset and merges two supersets', async () => {
    const joined = await mountReorderFixture([
      programExercise('A', 1, 'g1'), programExercise('B', 2, 'g1'), programExercise('C', 3, null),
    ])
    await joined.wrapper.find('[data-testid="link-blocks"]').trigger('click')
    await saveProgram(joined.wrapper)
    const joinedGroups = joined.updateProgram.mock.calls[0][1].exercises.map((e) => e.superset_group)
    expect(new Set(joinedGroups).size).toBe(1)
    expect(joinedGroups[0]).toBe('g1')

    const merged = await mountReorderFixture([
      programExercise('A', 1, 'g1'), programExercise('B', 2, 'g1'), programExercise('C', 3, 'g2'), programExercise('D', 4, 'g2'),
    ])
    await merged.wrapper.find('[data-testid="link-blocks"]').trigger('click')
    expect(merged.wrapper.findAll('[data-testid="superset-block"]')).toHaveLength(1)
    await saveProgram(merged.wrapper)
    expect(new Set(merged.updateProgram.mock.calls[0][1].exercises.map((e) => e.superset_group)).size).toBe(1)
  })

  it('unlinks a superset: members become standalone and keep their sets and order', async () => {
    const { wrapper, updateProgram } = await mountReorderFixture([
      withSets(programExercise('A', 1, 'g1'), 2), withSets(programExercise('B', 2, 'g1'), 2), programExercise('C', 3, null),
    ])
    await wrapper.find('[data-testid="unlink-block"]').trigger('click')

    expect(wrapper.findAll('[data-testid="superset-block"]')).toHaveLength(0)
    expect(wrapper.findAll('[data-testid="exercise-block"]')).toHaveLength(3)
    expect(wrapper.findAll('[data-testid="link-blocks"]')).toHaveLength(2)

    await saveProgram(wrapper)
    const payload = updateProgram.mock.calls[0][1]
    expect(payload.exercises.map((e) => [e.exercise_id, e.superset_group])).toEqual([['A', null], ['B', null], ['C', null]])
    expect(payload.exercises[0].sets).toHaveLength(2)
    expect(payload.exercises[1].sets).toHaveLength(2)
  })
})
