import { describe, expect, it, beforeEach, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { createI18n } from 'vue-i18n'

import ExerciseCard from '@/components/workout/ExerciseCard.vue'
import { useWorkoutsStore } from '@/stores/workouts'
import en from '@/locales/en'
import type { Exercise, PreFillSet, ProgramSet, WorkoutSet } from '@/types'

function makeI18n() {
  return createI18n({ legacy: false, locale: 'en', fallbackLocale: 'en', messages: { en } })
}

const BASE_EXERCISE: Exercise = {
  id: 'ex-1',
  name: 'Barbell Bench Press',
  muscle_group: 'Chest',
  equipment: 'Barbell',
  is_custom: false,
  is_assisted: false,
  name_ru: 'Жим штанги лёжа',
  gif_url: '/gifs/barbell-bench-press.gif',
}

function mountCard(exercise: Exercise, overrides: Partial<{
  loggedSets: WorkoutSet[]
  templateSets: ProgramSet[]
  preFillSets: PreFillSet[]
  extraSetNumbers: number[]
}> = {}) {
  return mount(ExerciseCard, {
    props: {
      exercise,
      loggedSets: [],
      templateSets: [],
      preFillSets: [],
      extraSetNumbers: [],
      ...overrides,
    },
    global: { plugins: [makeI18n()] },
  })
}

describe('ExerciseCard — demo gif on request during workout', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
  })

  it('renders a how-to button when the exercise has a gif_url', () => {
    const wrapper = mountCard(BASE_EXERCISE)
    expect(wrapper.find('[data-testid="how-to-btn"]').exists()).toBe(true)
  })

  it('does NOT render the how-to button when gif_url is null', () => {
    const wrapper = mountCard({ ...BASE_EXERCISE, gif_url: null })
    expect(wrapper.find('[data-testid="how-to-btn"]').exists()).toBe(false)
  })

  it('is collapsed by default — no gif image shown until requested', () => {
    const wrapper = mountCard(BASE_EXERCISE)
    expect(wrapper.find('[data-testid="how-to-gif"]').exists()).toBe(false)
  })

  it('reveals the gif image with the correct src when the button is tapped', async () => {
    const wrapper = mountCard(BASE_EXERCISE)
    await wrapper.find('[data-testid="how-to-btn"]').trigger('click')
    const img = wrapper.find('[data-testid="how-to-gif"]')
    expect(img.exists()).toBe(true)
    expect(img.attributes('src')).toBe('/gifs/barbell-bench-press.gif')
  })

  it('toggles the gif off on a second tap', async () => {
    const wrapper = mountCard(BASE_EXERCISE)
    const btn = wrapper.find('[data-testid="how-to-btn"]')
    await btn.trigger('click')
    expect(wrapper.find('[data-testid="how-to-gif"]').exists()).toBe(true)
    await btn.trigger('click')
    expect(wrapper.find('[data-testid="how-to-gif"]').exists()).toBe(false)
  })
})

describe('ExerciseCard — RPE prompt visibility', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
  })

  const templateSets: ProgramSet[] = [
    { id: 'ts-1', program_exercise_id: 'pe-1', set_number: 1, target_reps: 10, target_weight_kg: 20, is_warmup: true },
    { id: 'ts-2', program_exercise_id: 'pe-1', set_number: 2, target_reps: 8, target_weight_kg: 40, is_warmup: false },
    { id: 'ts-3', program_exercise_id: 'pe-1', set_number: 3, target_reps: 8, target_weight_kg: 40, is_warmup: false },
  ]

  function loggedSet(setNumber: number, isWarmup: boolean, rpe: number | null = null): WorkoutSet {
    return {
      id: `ws-${setNumber}`,
      workout_id: 'w-1',
      exercise_id: 'ex-1',
      set_number: setNumber,
      weight_kg: 40,
      reps: 8,
      is_warmup: isWarmup,
      logged_at: '2026-07-10T00:00:00Z',
      rpe,
      rest_seconds: null,
    }
  }

  it('does not show the RPE prompt while a warmup set is in focus', () => {
    const wrapper = mountCard(BASE_EXERCISE, { templateSets })
    expect(wrapper.findAll('[data-testid="rpe-picker"]')).toHaveLength(0)
  })

  it('does not show the RPE prompt for the first working set', () => {
    const wrapper = mountCard(BASE_EXERCISE, {
      templateSets,
      loggedSets: [loggedSet(1, true)],
    })
    expect(wrapper.findAll('[data-testid="rpe-picker"]')).toHaveLength(0)
  })

  it('shows the RPE prompt for the second working set', () => {
    const wrapper = mountCard(BASE_EXERCISE, {
      templateSets,
      loggedSets: [loggedSet(1, true), loggedSet(2, false)],
    })
    expect(wrapper.findAll('[data-testid="rpe-picker"]')).toHaveLength(1)
  })

  it('lets an unrated logged working set be reopened and rated afterwards', async () => {
    const wrapper = mountCard(BASE_EXERCISE, {
      templateSets,
      loggedSets: [loggedSet(1, true), loggedSet(2, false), loggedSet(3, false)],
    })
    // All planned sets are logged: nothing in focus until a row is tapped.
    expect(wrapper.findAll('[data-testid="rpe-picker"]')).toHaveLength(0)
    await wrapper.find('[data-testid="set-row-3"]').trigger('click')
    expect(wrapper.findAll('[data-testid="rpe-picker"]')).toHaveLength(1)
  })

  it('shows the RPE prompt for an extra working set beyond the plan', async () => {
    const wrapper = mountCard(BASE_EXERCISE, {
      templateSets,
      loggedSets: [loggedSet(1, true), loggedSet(2, false), loggedSet(3, false), loggedSet(4, false)],
      extraSetNumbers: [4],
    })
    await wrapper.find('[data-testid="set-row-4"]').trigger('click')
    expect(wrapper.findAll('[data-testid="rpe-picker"]')).toHaveLength(1)
  })

  it('logs the set with the chosen RPE', async () => {
    const store = useWorkoutsStore()
    const logSet = vi.spyOn(store, 'logSet').mockResolvedValue(loggedSet(3, false))
    const wrapper = mountCard(BASE_EXERCISE, {
      templateSets,
      loggedSets: [loggedSet(1, true), loggedSet(2, false)],
    })
    await wrapper.find('[data-testid="rpe-8"]').trigger('click')
    await wrapper.find('[data-testid="record-btn"]').trigger('click')
    await flushPromises()
    expect(logSet).toHaveBeenCalledWith(expect.objectContaining({ set_number: 3, rpe: 8, is_warmup: false }))
    expect(wrapper.emitted('setLogged')).toHaveLength(1)
  })
})

describe('ExerciseCard — set entry', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
  })

  const templateSets: ProgramSet[] = [
    { id: 'ts-1', program_exercise_id: 'pe-1', set_number: 1, target_reps: 12, target_weight_kg: 60, is_warmup: false },
    { id: 'ts-2', program_exercise_id: 'pe-1', set_number: 2, target_reps: 12, target_weight_kg: 60, is_warmup: false },
  ]

  function logged(setNumber: number): WorkoutSet {
    return {
      id: `ws-${setNumber}`, workout_id: 'w-1', exercise_id: 'ex-1', set_number: setNumber,
      weight_kg: 60, reps: 12, is_warmup: false, logged_at: '2026-07-10T00:00:00Z', rpe: null, rest_seconds: null,
    }
  }

  it('steps weight by 2.5 and reps by 1, then logs exactly those values', async () => {
    const store = useWorkoutsStore()
    const logSet = vi.spyOn(store, 'logSet').mockResolvedValue(logged(1))
    const wrapper = mountCard(BASE_EXERCISE, { templateSets })
    await wrapper.find('[data-testid="weight-inc"]').trigger('click')
    await wrapper.find('[data-testid="reps-dec"]').trigger('click')
    await wrapper.find('[data-testid="record-btn"]').trigger('click')
    await flushPromises()
    expect(logSet).toHaveBeenCalledWith(expect.objectContaining({
      exercise_id: 'ex-1', set_number: 1, weight_kg: 62.5, reps: 11, is_warmup: false,
    }))
  })

  it('moves focus to the next unlogged set after logging', async () => {
    const wrapper = mountCard(BASE_EXERCISE, { templateSets })
    expect(wrapper.find('[data-testid="set-row-1"]').attributes('aria-current')).toBe('true')
    await wrapper.setProps({ loggedSets: [logged(1)] })
    expect(wrapper.find('[data-testid="set-row-2"]').attributes('aria-current')).toBe('true')
  })

  it('shows a progression suggestion line and prefills the suggested weight', () => {
    const store = useWorkoutsStore()
    store.suggestions = {
      'ex-1': { type: 'weight', suggested_weight_kg: 62.5, suggested_reps: null, increment: 2.5, reason: 'hit_target' },
    }
    const wrapper = mountCard(BASE_EXERCISE, { templateSets })
    expect(wrapper.find('[data-testid="recommendation"]').text()).toContain('62.5')
    expect((wrapper.find('[data-testid="weight-input"]').element as HTMLInputElement).value).toBe('62.5')
  })

  it('uses a minus sign in the suggestion for assist machines', () => {
    const store = useWorkoutsStore()
    store.suggestions = {
      'ex-1': { type: 'weight', suggested_weight_kg: 57.5, suggested_reps: null, increment: 2.5, reason: 'hit_target' },
    }
    const wrapper = mountCard({ ...BASE_EXERCISE, is_assisted: true }, { templateSets })
    expect(wrapper.find('[data-testid="recommendation"]').text()).toContain('(-2.5)')
  })

  it('shows last session sets as a reference line', () => {
    const wrapper = mountCard(BASE_EXERCISE, {
      templateSets,
      preFillSets: [
        { set_number: 1, weight_kg: 65, reps: 12, is_warmup: false },
        { set_number: 2, weight_kg: 75, reps: 10, is_warmup: false },
      ],
    })
    expect(wrapper.find('[data-testid="last-time"]').text()).toContain('65×12 · 75×10')
  })

  it('edits a logged set in place instead of creating a new one', async () => {
    const store = useWorkoutsStore()
    const logSet = vi.spyOn(store, 'logSet')
    const updateSet = vi.spyOn(store, 'updateSet').mockResolvedValue(logged(1))
    const wrapper = mountCard(BASE_EXERCISE, { templateSets, loggedSets: [logged(1)] })
    await wrapper.find('[data-testid="set-row-1"]').trigger('click')
    await wrapper.find('[data-testid="weight-inc"]').trigger('click')
    await wrapper.find('[data-testid="record-btn"]').trigger('click')
    await flushPromises()
    expect(logSet).not.toHaveBeenCalled()
    expect(updateSet).toHaveBeenCalledWith('ws-1', expect.objectContaining({ weight_kg: 62.5, reps: 12 }))
  })

  it('emits deleteSet for a logged set, removeTemplate for a planned one, removeExtra for an extra', async () => {
    const wrapper = mountCard(BASE_EXERCISE, { templateSets, loggedSets: [logged(1)], extraSetNumbers: [3] })
    await wrapper.find('[data-testid="set-row-1"]').trigger('click')
    await wrapper.find('[data-testid="set-secondary"]').trigger('click')
    expect(wrapper.emitted('deleteSet')![0]).toEqual(['ws-1'])

    await wrapper.find('[data-testid="set-row-2"]').trigger('click')
    await wrapper.find('[data-testid="set-secondary"]').trigger('click')
    expect(wrapper.emitted('removeTemplate')![0]).toEqual([{ exerciseId: 'ex-1', setNumber: 2 }])

    await wrapper.find('[data-testid="set-row-3"]').trigger('click')
    await wrapper.find('[data-testid="set-secondary"]').trigger('click')
    expect(wrapper.emitted('removeExtra')![0]).toEqual(['ex-1', 3])
  })

  it('emits addSet from the add-set button', async () => {
    const wrapper = mountCard(BASE_EXERCISE, { templateSets })
    await wrapper.find('[data-testid="add-set"]').trigger('click')
    expect(wrapper.emitted('addSet')![0]).toEqual(['ex-1'])
  })
})

describe('ExerciseCard — progress indicator on assist machines', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
  })

  const templateSets: ProgramSet[] = [
    { id: 'ts-1', program_exercise_id: 'pe-1', set_number: 1, target_reps: 8, target_weight_kg: 64, is_warmup: false },
  ]

  function loggedSet(weightKg: number, reps: number): WorkoutSet {
    return {
      id: 'ws-1',
      workout_id: 'w-1',
      exercise_id: 'ex-1',
      set_number: 1,
      weight_kg: weightKg,
      reps,
      is_warmup: false,
      logged_at: '2026-07-10T00:00:00Z',
      rpe: null,
      rest_seconds: null,
    }
  }

  function preFillSet(weightKg: number, reps: number): PreFillSet {
    return { set_number: 1, weight_kg: weightKg, reps, is_warmup: false }
  }

  // Real scenario: Val's assisted-pull-up counterweight dropped 68kg -> 64kg
  // (same reps) — less assistance means MORE actual progress, not less.
  it('shows a lower assist weight (same reps) as progress, not regression', () => {
    const wrapper = mountCard({ ...BASE_EXERCISE, is_assisted: true }, {
      templateSets,
      loggedSets: [loggedSet(64, 8)],
      preFillSets: [preFillSet(68, 8)],
    })
    expect(wrapper.find('[data-testid="progress-up"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="progress-down"]').exists()).toBe(false)
  })

  it('shows the same weight drop as regression for a non-assisted exercise', () => {
    const wrapper = mountCard({ ...BASE_EXERCISE, is_assisted: false }, {
      templateSets,
      loggedSets: [loggedSet(64, 8)],
      preFillSets: [preFillSet(68, 8)],
    })
    expect(wrapper.find('[data-testid="progress-down"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="progress-up"]').exists()).toBe(false)
  })
})
