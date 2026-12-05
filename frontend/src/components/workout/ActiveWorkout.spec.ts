import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { createI18n } from 'vue-i18n'

import ActiveWorkout from '@/components/workout/ActiveWorkout.vue'
import { useWorkoutsStore } from '@/stores/workouts'
import { useProgramsStore } from '@/stores/programs'
import en from '@/locales/en'
import type { Program, ProgramExercise, WorkoutSet } from '@/types'

function programExercise(id: string, order: number, setCount: number, group: string | null = null): ProgramExercise {
  return {
    id: `pe-${id}`,
    program_id: 'p-1',
    exercise_id: id,
    superset_group: group,
    order,
    exercise: {
      id, name: id.toUpperCase(), muscle_group: 'Chest', equipment: 'Barbell',
      is_custom: false, is_assisted: false, name_ru: null, gif_url: null,
    },
    sets: Array.from({ length: setCount }, (_, i) => ({
      id: `ps-${id}-${i + 1}`, program_exercise_id: `pe-${id}`,
      set_number: i + 1, target_reps: 8, target_weight_kg: 50, is_warmup: false,
    })),
  }
}

async function mountWorkout(exercises: ProgramExercise[], logged: WorkoutSet[] = [], restTimerDisabled = true) {
  const pinia = createPinia()
  setActivePinia(pinia)
  const workouts = useWorkoutsStore()
  const programs = useProgramsStore()
  workouts.activeWorkout = {
    id: 'w-1', program_id: 'p-1', program_version: 1,
    started_at: '2026-12-05T10:00:00Z', completed_at: null, sets: logged,
  } as never
  vi.spyOn(workouts, 'fetchRestTimerSetting').mockResolvedValue(90)
  vi.spyOn(programs, 'fetchProgram').mockResolvedValue({
    id: 'p-1', name: 'Day 1', rest_timer_disabled: restTimerDisabled, exercises,
  } as unknown as Program)
  // Behave like the real store: a logged set lands in the active workout.
  vi.spyOn(workouts, 'logSet').mockImplementation(async (data) => {
    const set = {
      id: `ws-${data.exercise_id}-${data.set_number}`, workout_id: 'w-1', exercise_id: data.exercise_id,
      set_number: data.set_number, weight_kg: data.weight_kg, reps: data.reps, is_warmup: data.is_warmup,
      logged_at: '2026-12-05T10:05:00Z', rpe: data.rpe ?? null, rest_seconds: null,
    } as WorkoutSet
    workouts.activeWorkout!.sets.push(set)
    return set
  })
  const wrapper = mount(ActiveWorkout, {
    global: { plugins: [pinia, createI18n({ legacy: false, locale: 'en', messages: { en } })] },
  })
  await flushPromises()
  return { wrapper, workouts }
}

function title(wrapper: ReturnType<typeof mount>) {
  return wrapper.find('h2').text()
}

async function record(wrapper: ReturnType<typeof mount>) {
  await wrapper.find('[data-testid="record-btn"]').trigger('click')
  await flushPromises()
}

describe('ActiveWorkout — focus on one block at a time', () => {
  beforeEach(() => {
    vi.useFakeTimers()
  })
  afterEach(() => {
    vi.useRealTimers()
  })

  it('shows only the first block and marks it current in the progress strip', async () => {
    const { wrapper } = await mountWorkout([programExercise('bench', 1, 2), programExercise('row', 2, 2)])
    expect(title(wrapper)).toBe('BENCH')
    expect(wrapper.findAll('h2')).toHaveLength(1)
    const states = wrapper.findAll('[data-testid="block-progress"] > div').map((el) => el.attributes('data-state'))
    expect(states).toEqual(['current', 'todo'])
  })

  it('resumes on the first block that still has unlogged sets', async () => {
    const logged = [1, 2].map((n) => ({
      id: `ws-bench-${n}`, workout_id: 'w-1', exercise_id: 'bench', set_number: n, weight_kg: 50, reps: 8,
      is_warmup: false, logged_at: '2026-12-05T10:05:00Z', rpe: null, rest_seconds: null,
    })) as WorkoutSet[]
    const { wrapper } = await mountWorkout([programExercise('bench', 1, 2), programExercise('row', 2, 2)], logged)
    expect(title(wrapper)).toBe('ROW')
    const states = wrapper.findAll('[data-testid="block-progress"] > div').map((el) => el.attributes('data-state'))
    expect(states).toEqual(['done', 'current'])
  })

  it('stays on the block while it still has sets, then advances to the next unfinished block', async () => {
    const { wrapper } = await mountWorkout([programExercise('bench', 1, 2), programExercise('row', 2, 1)])
    await record(wrapper)
    await vi.advanceTimersByTimeAsync(1000)
    expect(title(wrapper)).toBe('BENCH')

    await record(wrapper)
    expect(title(wrapper)).toBe('BENCH') // brief pause so the logged set is seen
    await vi.advanceTimersByTimeAsync(1000)
    await flushPromises()
    expect(title(wrapper)).toBe('ROW')
  })

  it('wraps around to an earlier unfinished block after finishing the last one', async () => {
    const { wrapper } = await mountWorkout([programExercise('bench', 1, 1), programExercise('row', 2, 1)])
    await wrapper.find('[data-testid="nav-next"]').trigger('click')
    expect(title(wrapper)).toBe('ROW')
    await record(wrapper)
    await vi.advanceTimersByTimeAsync(1000)
    await flushPromises()
    expect(title(wrapper)).toBe('BENCH')
  })

  it('does not jump away when the user navigates to an already finished block', async () => {
    const { wrapper } = await mountWorkout([
      programExercise('bench', 1, 1), programExercise('row', 2, 1), programExercise('fly', 3, 1),
    ])
    await record(wrapper)
    await vi.advanceTimersByTimeAsync(1000)
    expect(title(wrapper)).toBe('ROW')
    await wrapper.find('[data-testid="nav-prev"]').trigger('click')
    await vi.advanceTimersByTimeAsync(1000)
    expect(title(wrapper)).toBe('BENCH')
  })

  it('advances past a whole superset and stays when nothing is left', async () => {
    const { wrapper } = await mountWorkout([
      programExercise('bench', 1, 1, 'g1'), programExercise('row', 2, 1, 'g1'), programExercise('fly', 3, 1),
    ])
    expect(wrapper.text()).toContain('SUPERSET A')
    await record(wrapper) // A1 → A2
    await vi.advanceTimersByTimeAsync(1000)
    expect(wrapper.text()).toContain('SUPERSET A')
    await record(wrapper) // A2 completes the block
    await vi.advanceTimersByTimeAsync(1000)
    await flushPromises()
    expect(title(wrapper)).toBe('FLY')
    await record(wrapper)
    await vi.advanceTimersByTimeAsync(1000)
    await flushPromises()
    expect(wrapper.find('[data-testid="all-done"]').exists()).toBe(true)
  })

  it('navigates with the prev/next buttons and names the neighbours', async () => {
    const { wrapper } = await mountWorkout([programExercise('bench', 1, 1), programExercise('row', 2, 1)])
    expect(wrapper.find('[data-testid="nav-prev"]').attributes('disabled')).toBeDefined()
    expect(wrapper.find('[data-testid="nav-next"]').text()).toContain('ROW')
    await wrapper.find('[data-testid="nav-next"]').trigger('click')
    expect(title(wrapper)).toBe('ROW')
    expect(wrapper.find('[data-testid="nav-prev"]').text()).toContain('BENCH')
    expect(wrapper.find('[data-testid="nav-next"]').attributes('disabled')).toBeDefined()
  })
})

describe('ActiveWorkout — all exercises drawer', () => {
  it('lists every block, jumps to a tapped block and closes', async () => {
    const { wrapper } = await mountWorkout([programExercise('bench', 1, 2), programExercise('row', 2, 2)])
    expect(wrapper.find('[data-testid="exercise-drawer"]').exists()).toBe(false)
    await wrapper.find('[data-testid="nav-all"]').trigger('click')
    const drawer = wrapper.find('[data-testid="exercise-drawer"]')
    expect(drawer.find('[data-testid="drawer-block-0"]').text()).toContain('BENCH')
    expect(drawer.find('[data-testid="drawer-block-1"]').text()).toContain('ROW')

    await drawer.find('[data-testid="drawer-block-1"] [data-testid="drawer-select"]').trigger('click')
    expect(wrapper.find('[data-testid="exercise-drawer"]').exists()).toBe(false)
    expect(title(wrapper)).toBe('ROW')
  })

  it('removes an exercise only after confirmation and deletes its logged sets', async () => {
    const { wrapper, workouts } = await mountWorkout([programExercise('bench', 1, 2), programExercise('row', 2, 2)])
    const deleteExerciseSets = vi.spyOn(workouts, 'deleteExerciseSets').mockResolvedValue(undefined)
    await wrapper.find('[data-testid="nav-all"]').trigger('click')
    const block = () => wrapper.find('[data-testid="drawer-block-0"]')
    await block().find('[data-testid="drawer-remove"]').trigger('click')
    expect(deleteExerciseSets).not.toHaveBeenCalled()
    await block().find('[data-testid="drawer-confirm-yes"]').trigger('click')
    expect(deleteExerciseSets).toHaveBeenCalledWith('bench')
    expect(wrapper.find('[data-testid="drawer-block-1"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="drawer-block-0"]').text()).toContain('ROW')
  })

  it('adds an extra set from the drawer', async () => {
    const { wrapper } = await mountWorkout([programExercise('bench', 1, 1)])
    await wrapper.find('[data-testid="nav-all"]').trigger('click')
    await wrapper.find('[data-testid="drawer-add-set-bench"]').trigger('click')
    await wrapper.find('[data-testid="drawer-select"]').trigger('click')
    expect(wrapper.find('[data-testid="set-row-2"]').exists()).toBe(true)
  })
})

describe('ActiveWorkout — rest screen', () => {
  beforeEach(() => {
    vi.useFakeTimers()
  })
  afterEach(() => {
    vi.useRealTimers()
  })

  const rest = (wrapper: ReturnType<typeof mount>) => wrapper.find('[data-testid="rest-screen"]')

  it('replaces the focus screen after a set and returns to it on skip', async () => {
    const { wrapper } = await mountWorkout([programExercise('bench', 1, 3)], [], false)
    expect(rest(wrapper).exists()).toBe(false)
    await record(wrapper)
    expect(rest(wrapper).exists()).toBe(true)
    expect(wrapper.find('[data-testid="record-btn"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="discard-btn"]').exists()).toBe(true) // header stays
    expect(wrapper.find('[data-testid="rest-remaining"]').text()).toBe('1:30')

    await wrapper.find('[data-testid="rest-skip"]').trigger('click')
    expect(rest(wrapper).exists()).toBe(false)
    expect(title(wrapper)).toBe('BENCH')
  })

  it('asks in an in-app sheet before discarding a workout with logged sets', async () => {
    const confirmSpy = vi.spyOn(window, 'confirm')
    const { wrapper } = await mountWorkout([programExercise('bench', 1, 3)], [], false)
    await record(wrapper)
    await wrapper.find('[data-testid="discard-btn"]').trigger('click')
    expect(confirmSpy).not.toHaveBeenCalled()
    expect(wrapper.find('[data-testid="confirm-sheet"]').exists()).toBe(true)
    await wrapper.find('[data-testid="confirm-sheet-cancel"]').trigger('click')
    expect(wrapper.find('[data-testid="confirm-sheet"]').exists()).toBe(false)
    expect(wrapper.vm.discarding).toBe(false)
    await wrapper.find('[data-testid="discard-btn"]').trigger('click')
    await wrapper.find('[data-testid="confirm-sheet-confirm"]').trigger('click')
    expect(wrapper.vm.discarding).toBe(true)
    confirmSpy.mockRestore()
  })

  it('returns to the focus screen and vibrates when the rest runs out', async () => {
    const vibrate = vi.fn()
    Object.defineProperty(navigator, 'vibrate', { value: vibrate, configurable: true })
    const { wrapper } = await mountWorkout([programExercise('bench', 1, 3)], [], false)
    await record(wrapper)
    await vi.advanceTimersByTimeAsync(91_000)
    expect(rest(wrapper).exists()).toBe(false)
    expect(vibrate).toHaveBeenCalledTimes(1)
    expect(wrapper.find('[data-testid="record-btn"]').exists()).toBe(true)
  })

  it('does not vibrate when skipped, and a tap on the screen does not close it', async () => {
    const vibrate = vi.fn()
    Object.defineProperty(navigator, 'vibrate', { value: vibrate, configurable: true })
    const { wrapper } = await mountWorkout([programExercise('bench', 1, 3)], [], false)
    await record(wrapper)
    await rest(wrapper).trigger('click')
    expect(rest(wrapper).exists()).toBe(true)
    await wrapper.find('[data-testid="rest-skip"]').trigger('click')
    expect(vibrate).not.toHaveBeenCalled()
  })

  it('adjusts the remaining time with +30 / −15', async () => {
    const { wrapper } = await mountWorkout([programExercise('bench', 1, 3)], [], false)
    await record(wrapper)
    await wrapper.find('[data-testid="rest-plus"]').trigger('click')
    expect(wrapper.find('[data-testid="rest-remaining"]').text()).toBe('2:00')
    expect(rest(wrapper).text()).toContain('of 2:00')
    await wrapper.find('[data-testid="rest-minus"]').trigger('click')
    expect(wrapper.find('[data-testid="rest-remaining"]').text()).toBe('1:45')
  })

  it('does not start a rest when the program disables the timer', async () => {
    const { wrapper } = await mountWorkout([programExercise('bench', 1, 3)], [], true)
    await record(wrapper)
    expect(rest(wrapper).exists()).toBe(false)
  })

  it('names the next set of the same exercise', async () => {
    const { wrapper } = await mountWorkout([programExercise('bench', 1, 3)], [], false)
    await record(wrapper)
    expect(wrapper.find('[data-testid="rest-label"]').text()).toBe('Rest')
    expect(wrapper.find('[data-testid="rest-next"]').text()).toBe('Next: BENCH · set 2 · 50 × 8')
  })

  it('names the next exercise when the block is finished', async () => {
    const { wrapper } = await mountWorkout([programExercise('bench', 1, 1), programExercise('row', 2, 2)], [], false)
    await record(wrapper)
    expect(wrapper.find('[data-testid="rest-next"]').text()).toBe('Next: ROW · set 1 · 50 × 8')
  })

  it('shows the round and every member of the next round for a superset', async () => {
    const { wrapper } = await mountWorkout([
      programExercise('bench', 1, 3, 'g1'), programExercise('row', 2, 3, 'g1'),
    ], [], false)
    await record(wrapper) // A1: no rest yet
    expect(rest(wrapper).exists()).toBe(false)
    await record(wrapper) // A2: round 1 done
    expect(wrapper.find('[data-testid="rest-label"]').text()).toBe('Rest · round 1/3')
    const next = wrapper.find('[data-testid="rest-next"]').text()
    expect(next).toContain('Next · Superset A · round 2')
    expect(next).toContain('A1 BENCH')
    expect(next).toContain('A2 ROW')
    expect(next).toContain('50 × 8')
  })
})

describe('ActiveWorkout — finish summary', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    // The summary reads comparison data (previous workout, exercise history); none here.
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: false, status: 404, json: async () => ({}) })))
  })
  afterEach(() => {
    vi.useRealTimers()
    vi.unstubAllGlobals()
  })

  it('opens the full-screen summary on Done without saving anything yet', async () => {
    const { wrapper, workouts } = await mountWorkout([programExercise('bench', 1, 2)], [], true)
    const complete = vi.spyOn(workouts, 'completeWorkout')
    await record(wrapper)
    await wrapper.find('[data-testid="finish-btn"]').trigger('click')
    expect(wrapper.find('[data-testid="workout-summary"]').exists()).toBe(true)
    expect(complete).not.toHaveBeenCalled()
  })

  it('"Keep going" returns to the workout with every logged set intact', async () => {
    const { wrapper, workouts } = await mountWorkout([programExercise('bench', 1, 2)], [], true)
    const complete = vi.spyOn(workouts, 'completeWorkout')
    await record(wrapper)
    await wrapper.find('[data-testid="finish-btn"]').trigger('click')
    await wrapper.find('[data-testid="summary-cancel"]').trigger('click')
    expect(wrapper.find('[data-testid="workout-summary"]').exists()).toBe(false)
    expect(complete).not.toHaveBeenCalled()
    expect(workouts.activeWorkout?.sets).toHaveLength(1)
  })

  it('"Save" completes the workout and clears the active one', async () => {
    const { wrapper, workouts } = await mountWorkout([programExercise('bench', 1, 2)], [], true)
    const complete = vi.spyOn(workouts, 'completeWorkout').mockResolvedValue({} as never)
    await record(wrapper)
    await wrapper.find('[data-testid="finish-btn"]').trigger('click')
    await wrapper.find('[data-testid="summary-confirm"]').trigger('click')
    await flushPromises()
    expect(complete).toHaveBeenCalledTimes(1)
    expect(workouts.activeWorkout).toBeNull()
  })

  it('keeps the summary open and the data when saving fails', async () => {
    const { wrapper, workouts } = await mountWorkout([programExercise('bench', 1, 2)], [], true)
    vi.spyOn(workouts, 'completeWorkout').mockRejectedValue(new Error('boom'))
    await record(wrapper)
    await wrapper.find('[data-testid="finish-btn"]').trigger('click')
    await wrapper.find('[data-testid="summary-confirm"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="workout-summary"]').exists()).toBe(true)
    expect(workouts.activeWorkout?.sets).toHaveLength(1)
  })
})
