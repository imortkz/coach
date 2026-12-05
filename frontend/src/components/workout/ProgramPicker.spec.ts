import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { createI18n } from 'vue-i18n'
import ProgramPicker from '@/components/workout/ProgramPicker.vue'
import { useProgramsStore } from '@/stores/programs'
import { useRecentWorkoutsStore } from '@/stores/recent'
import en from '@/locales/en'
import type { Program, Workout } from '@/types'

function program(id: string, name: string, superset = false): Program {
  const ex = (n: number, group: string | null) => ({
    id: `pe${id}${n}`, program_id: id, exercise_id: `e${n}`, superset_group: group, order: n, sets: [],
    exercise: { id: `e${n}`, name: `Ex${n}`, muscle_group: 'Chest', equipment: 'Barbell', is_custom: false, is_assisted: false },
  })
  return {
    id, name, created_at: '', rest_timer_disabled: false,
    exercises: [ex(1, superset ? 'g' : null), ex(2, superset ? 'g' : null), ex(3, null), ex(4, null), ex(5, null)],
  } as Program
}

function done(program_id: string, completed_at: string): Workout {
  return { id: `${program_id}${completed_at}`, program_id, program_version: 1, started_at: completed_at, completed_at, sets: [] }
}

function mountPicker(programs: Program[], workouts: Workout[]) {
  const pinia = createPinia()
  setActivePinia(pinia)
  const programsStore = useProgramsStore()
  const recent = useRecentWorkoutsStore()
  vi.spyOn(programsStore, 'fetchPrograms').mockImplementation(async () => { programsStore.programs = programs })
  vi.spyOn(recent, 'load').mockImplementation(async () => { recent.workouts = workouts; recent.loaded = true })
  return mount(ProgramPicker, {
    global: { plugins: [pinia, createI18n({ legacy: false, locale: 'en', messages: { en } })], stubs: { 'router-link': true } },
  })
}

describe('ProgramPicker (Today)', () => {
  beforeEach(() => vi.clearAllMocks())

  it('offers the program that has waited longest as the next one and starts it', async () => {
    const wrapper = mountPicker(
      [program('d1', 'Day 1', true), program('d2', 'Day 2'), program('d3', 'Day 3')],
      [done('d1', '2026-12-03T10:00:00Z'), done('d2', '2026-11-18T10:00:00Z'), done('d3', '2026-11-20T10:00:00Z')],
    )
    await flushPromises()
    const next = wrapper.find('[data-testid="next-program"]')
    expect(next.text()).toContain('Day 2')
    expect(next.text()).toContain('5 exercises')
    await wrapper.find('[data-testid="start-next"]').trigger('click')
    expect(wrapper.emitted('select')?.[0]).toEqual(['d2'])
  })

  it('shows chips with a "+N" overflow, and the superset count', async () => {
    const wrapper = mountPicker([program('d1', 'Day 1', true)], [])
    await flushPromises()
    const next = wrapper.find('[data-testid="next-program"]')
    expect(next.text()).toContain('1 superset')
    expect(next.text()).toContain('Ex1')
    expect(next.text()).toContain('+2')
  })

  it('lists the other programs and a tap starts that program', async () => {
    const wrapper = mountPicker(
      [program('d1', 'Day 1'), program('d2', 'Day 2')],
      [done('d1', '2026-12-03T10:00:00Z')],
    )
    await flushPromises()
    const others = wrapper.findAll('[data-testid="other-program"]')
    expect(others).toHaveLength(1)
    expect(others[0].text()).toContain('Day 1')
    await others[0].trigger('click')
    expect(wrapper.emitted('select')?.[0]).toEqual(['d1'])
  })

  it('shows the metrics and no coach card yet', async () => {
    const wrapper = mountPicker([program('d1', 'Day 1')], [])
    await flushPromises()
    const metrics = wrapper.find('[data-testid="today-metrics"]')
    expect(metrics.text()).toContain('workouts this week')
    expect(wrapper.find('[data-testid="coach-slot"]').exists()).toBe(false)
  })
})
