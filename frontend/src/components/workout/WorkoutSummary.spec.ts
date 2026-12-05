import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createI18n } from 'vue-i18n'
import WorkoutSummary from '@/components/workout/WorkoutSummary.vue'
import en from '@/locales/en'
import type { Workout, WorkoutSet } from '@/types'

function ws(exercise_id: string, weight_kg: number, reps: number, is_warmup = false): WorkoutSet {
  return {
    id: Math.random().toString(), workout_id: 'w1', exercise_id, set_number: 1, weight_kg, reps, is_warmup,
    logged_at: '2026-12-05T10:05:00Z', rpe: null, rest_seconds: null,
  }
}

const current: Workout = {
  id: 'w1', program_id: 'p1', program_version: 1, started_at: '2026-12-05T10:00:00Z', completed_at: null,
  sets: [ws('bench', 40, 12, true), ws('bench', 80, 10), ws('bench', 80, 10), ws('row', 50, 10)],
}
// Previous workout of the program: volume 10000.
const previous = { ...current, id: 'w0', completed_at: '2026-11-28T11:00:00Z', sets: [ws('bench', 100, 100)] }

function respond(url: string): unknown {
  if (url.startsWith('/api/workouts?')) return { items: [previous] }
  if (url.includes('/exercises/bench/history')) {
    return { sessions: [{ date: '', best_weight: 75, total_volume: 0, sets: [
      { set_number: 1, weight_kg: 75, reps: 12, is_warmup: false, rpe: null },
      { set_number: 2, weight_kg: 120, reps: 5, is_warmup: true, rpe: null },
    ] }], suggestion: null }
  }
  if (url.includes('/exercises/row/history')) return { sessions: [], suggestion: null }
  return {}
}

function mountSummary() {
  return mount(WorkoutSummary, {
    props: { workout: current, programName: 'Day 1', exerciseNames: { bench: 'Bench press', row: 'Row' } },
    global: { plugins: [createI18n({ legacy: false, locale: 'en', messages: { en } })] },
  })
}

describe('WorkoutSummary', () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(new Date('2026-12-05T11:08:00Z'))
    vi.stubGlobal('fetch', vi.fn(async (url: string) => ({ ok: true, status: 200, json: async () => respond(url) })))
  })
  afterEach(() => {
    vi.useRealTimers()
    vi.unstubAllGlobals()
  })

  it('shows working sets, volume without warm-ups, and the change against the last workout', async () => {
    const wrapper = mountSummary()
    await flushPromises()
    expect(wrapper.text()).toContain('Day 1 · 1h 8m')
    expect(wrapper.find('[data-testid="summary-sets"]').text()).toBe('3')
    // 80×10 + 80×10 + 50×10 = 2100 kg against 10000 kg
    expect(wrapper.find('[data-testid="summary-volume"]').text()).toBe('2.1 t')
    expect(wrapper.find('[data-testid="summary-delta"]').text()).toBe('-79%')
  })

  it('lists a record when a working set beats the earlier best (warm-ups do not count as history)', async () => {
    const wrapper = mountSummary()
    await flushPromises()
    const records = wrapper.findAll('[data-testid="summary-record"]')
    expect(records).toHaveLength(1)
    expect(records[0].text()).toContain('Bench press 80 × 10')
    expect(records[0].text()).toContain('was 75')
  })

  it('still renders its own numbers when comparison data is unavailable', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: false, status: 500, json: async () => ({}) })))
    const wrapper = mountSummary()
    await flushPromises()
    expect(wrapper.find('[data-testid="summary-volume"]').text()).toBe('2.1 t')
    expect(wrapper.find('[data-testid="summary-delta"]').text()).toBe('—')
    expect(wrapper.findAll('[data-testid="summary-record"]')).toHaveLength(0)
  })

  it('renders no coach review until something is slotted in', async () => {
    const wrapper = mountSummary()
    await flushPromises()
    expect(wrapper.find('[data-testid="coach-review-slot"]').exists()).toBe(false)
  })

  it('emits confirm and cancel', async () => {
    const wrapper = mountSummary()
    await flushPromises()
    await wrapper.find('[data-testid="summary-confirm"]').trigger('click')
    await wrapper.find('[data-testid="summary-cancel"]').trigger('click')
    expect(wrapper.emitted('confirm')).toHaveLength(1)
    expect(wrapper.emitted('cancel')).toHaveLength(1)
  })
})
