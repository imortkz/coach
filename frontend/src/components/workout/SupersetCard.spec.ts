import { describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { createI18n } from 'vue-i18n'

import SupersetCard from '@/components/workout/SupersetCard.vue'
import { useWorkoutsStore } from '@/stores/workouts'
import en from '@/locales/en'
import type { ProgramExercise, WorkoutSet } from '@/types'

function member(
  id: string,
  name: string,
  flags: Pick<NonNullable<ProgramExercise['exercise']>, 'is_custom' | 'is_assisted'> = {
    is_custom: false,
    is_assisted: false,
  },
): ProgramExercise {
  return {
    id: `pe-${id}`,
    program_id: 'program-1',
    exercise_id: id,
    superset_group: 'group-1',
    order: id === 'bench' ? 1 : 2,
    exercise: {
      id,
      name,
      muscle_group: id === 'bench' ? 'Chest' : 'Back',
      equipment: 'Barbell',
      ...flags,
    },
    sets: [
      {
        id: `ps-${id}-1`, program_exercise_id: `pe-${id}`,
        set_number: 1, target_reps: 8, target_weight_kg: 60, is_warmup: false,
      },
      {
        id: `ps-${id}-2`, program_exercise_id: `pe-${id}`,
        set_number: 2, target_reps: 8, target_weight_kg: 60, is_warmup: false,
      },
    ],
  }
}

function logged(exerciseId: string): WorkoutSet {
  return {
    id: `set-${exerciseId}`,
    workout_id: 'workout-1',
    exercise_id: exerciseId,
    superset_group: 'group-1',
    set_number: 1,
    weight_kg: 60,
    reps: 8,
    is_warmup: false,
    logged_at: '2026-09-07T10:00:00Z',
    rpe: null,
    rest_seconds: null,
  }
}

describe('SupersetCard', () => {
  it('accepts fully typed custom and assisted exercise fixtures', () => {
    const customAssisted = member('machine-row', 'Machine Row', {
      is_custom: true,
      is_assisted: true,
    })

    expect(customAssisted.exercise).toMatchObject({
      is_custom: true,
      is_assisted: true,
    })
    expect(customAssisted.sets).toEqual(expect.arrayContaining([
      expect.objectContaining({
        id: 'ps-machine-row-1',
        program_exercise_id: 'pe-machine-row',
      }),
    ]))
  })

  function mountSuperset(overrides: Partial<{
    loggedSets: WorkoutSet[]
    skippedTemplateSets: Set<string>
  }> = {}) {
    const pinia = createPinia()
    setActivePinia(pinia)
    const wrapper = mount(SupersetCard, {
      props: {
        members: [member('bench', 'Bench'), member('row', 'Row')],
        loggedSets: [],
        preFill: {},
        extraSetNumbers: [],
        skippedTemplateSets: new Set<string>(),
        letter: 'A',
        ...overrides,
      },
      global: {
        plugins: [
          pinia,
          createI18n({ legacy: false, locale: 'en', messages: { en } }),
        ],
      },
    })
    return { wrapper, store: useWorkoutsStore() }
  }

  it('renders rounds and emits setLogged only after the final member of a round', async () => {
    const { wrapper, store } = mountSuperset()
    const logSet = vi.spyOn(store, 'logSet').mockResolvedValue(logged('bench'))

    expect(wrapper.findAll('[data-testid^="superset-round-"]')).toHaveLength(2)
    expect(wrapper.find('[data-testid="superset-cell-bench-1"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="superset-cell-row-1"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="record-btn"]').text()).toContain('Log A1 → A2')

    await wrapper.find('[data-testid="record-btn"]').trigger('click')
    await flushPromises()
    expect(wrapper.emitted('setLogged')).toBeUndefined()
    expect(logSet.mock.calls[0][0]).toMatchObject({ exercise_id: 'bench', set_number: 1, superset_group: 'group-1' })

    await wrapper.setProps({ loggedSets: [logged('bench')] })
    expect(wrapper.find('[data-testid="superset-member-row"]').attributes('data-active')).toBe('true')
    expect(wrapper.find('[data-testid="record-btn"]').text()).toContain('Log A2 → rest')
    await wrapper.find('[data-testid="record-btn"]').trigger('click')
    await flushPromises()
    expect(logSet.mock.calls[1][0]).toMatchObject({ exercise_id: 'row', set_number: 1 })
    expect(wrapper.emitted('setLogged')).toHaveLength(1)
  })

  it('keeps the remaining rows in their numbered rounds when a member set is skipped', async () => {
    const { wrapper, store } = mountSuperset({ skippedTemplateSets: new Set(['bench:1']) })
    vi.spyOn(store, 'logSet').mockResolvedValue(logged('row'))

    expect(wrapper.find('[data-testid="superset-cell-bench-1"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="superset-cell-row-1"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="superset-cell-bench-2"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="superset-cell-row-2"]').exists()).toBe(true)

    // Round 1 only has the row member, so logging it completes the round.
    await wrapper.find('[data-testid="record-btn"]').trigger('click')
    await flushPromises()
    expect(wrapper.emitted('setLogged')).toHaveLength(1)
  })

  it('starts rest only when a round becomes complete after members are logged out of order', async () => {
    const { wrapper, store } = mountSuperset()
    const logSet = vi.spyOn(store, 'logSet').mockResolvedValue(logged('row'))

    await wrapper.find('[data-testid="superset-cell-row-1"]').trigger('click')
    await wrapper.find('[data-testid="record-btn"]').trigger('click')
    await flushPromises()
    expect(logSet.mock.calls[0][0]).toMatchObject({ exercise_id: 'row', set_number: 1 })
    expect(wrapper.emitted('setLogged')).toBeUndefined()

    await wrapper.setProps({ loggedSets: [logged('row')] })
    await wrapper.find('[data-testid="record-btn"]').trigger('click')
    await flushPromises()

    expect(logSet).toHaveBeenCalledTimes(2)
    expect(logSet.mock.calls[1][0]).toMatchObject({ exercise_id: 'bench', set_number: 1 })
    expect(wrapper.emitted('setLogged')).toHaveLength(1)
  })

  it('shows the round counter and collapses the finished member', async () => {
    const { wrapper } = mountSuperset({ loggedSets: [logged('bench')] })
    expect(wrapper.text()).toContain('SUPERSET A')
    expect(wrapper.text()).toContain('round 1 of 2')
    // A1 is done and collapsed; A2 is the expanded one.
    expect(wrapper.find('[data-testid="superset-member-bench"]').attributes('data-active')).toBeUndefined()
    expect(wrapper.find('[data-testid="superset-member-row"]').attributes('data-active')).toBe('true')
  })

  it('emits addSet per member', async () => {
    const { wrapper } = mountSuperset()
    await wrapper.find('[data-testid="add-set-row"]').trigger('click')
    expect(wrapper.emitted('addSet')![0]).toEqual(['row'])
  })

  it('emits deleteSet for a logged set selected from the grid', async () => {
    const { wrapper } = mountSuperset({ loggedSets: [logged('bench')] })
    await wrapper.find('[data-testid="superset-cell-bench-1"]').trigger('click')
    await wrapper.find('[data-testid="set-secondary"]').trigger('click')
    expect(wrapper.emitted('deleteSet')![0]).toEqual(['set-bench'])
  })
})
