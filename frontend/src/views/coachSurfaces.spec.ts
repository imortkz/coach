import { beforeEach, describe, expect, it } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { createRouter, createMemoryHistory } from 'vue-router'
import i18n from '@/plugins/i18n'
import SettingsView from '@/views/SettingsView.vue'
import ProgramPicker from '@/components/workout/ProgramPicker.vue'
import WorkoutCard from '@/components/history/WorkoutCard.vue'
import { useCoachStore } from '@/stores/coach'
import { json, mockApi, noContent, REVIEW } from '@/test/coachApi'
import type { Workout } from '@/types'

const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/', component: { template: '<div />' } }] })
const global = { plugins: [i18n, router] }

const PROGRAM = {
  id: 'p1', name: 'Day 1', created_at: '2026-11-01T10:00:00', rest_timer_disabled: false,
  exercises: [{
    id: 'pe1', program_id: 'p1', exercise_id: 'bench', superset_group: null, order: 1, sets: [],
    exercise: { id: 'bench', name: 'Bench Press', muscle_group: 'Chest', equipment: 'Barbell', is_custom: false, is_assisted: false },
  }],
}
const PRE = {
  id: 'n1', workout_id: null, program_id: 'p1', kind: 'pre_workout', role: 'coach',
  text: 'Last time the bench stalled at 75 — start 72.5 and build up.', options: [], chosen_option: null, created_at: 'x',
}
const WORKOUT: Workout = {
  id: 'w1', program_id: 'p1', program_version: 1, started_at: '2026-12-01T10:00:00', completed_at: '2026-12-01T11:00:00', sets: [],
}

beforeEach(() => {
  setActivePinia(createPinia())
  i18n.global.locale.value = 'en'
})

describe('Profile: coach section', () => {
  it('is greyed out with a note when the server has the coach off', async () => {
    mockApi({ 'GET /api/coach/status': () => json({ enabled: false }) })
    const wrapper = mount(SettingsView, { global })
    await flushPromises()
    expect(wrapper.find('[data-testid="coach-disabled"]').text()).toBe('Coach is turned off on the server')
    expect(wrapper.find('[data-testid="coach-toggle-tips"]').attributes('disabled')).toBeDefined()
    expect(wrapper.find('[data-testid="coach-toggle-review"]').attributes('disabled')).toBeDefined()
  })

  it('stores both switches in localStorage', async () => {
    mockApi({ 'GET /api/coach/status': () => json({ enabled: true }) })
    const wrapper = mount(SettingsView, { global })
    await flushPromises()
    expect(wrapper.find('[data-testid="coach-disabled"]').exists()).toBe(false)
    const tips = wrapper.find('[data-testid="coach-toggle-tips"]')
    const review = wrapper.find('[data-testid="coach-toggle-review"]')
    expect(tips.attributes('aria-checked')).toBe('true')
    await tips.trigger('click')
    await review.trigger('click')
    expect(tips.attributes('aria-checked')).toBe('false')
    expect(localStorage.getItem('coach_tips')).toBe('0')
    expect(localStorage.getItem('coach_review')).toBe('0')
    await tips.trigger('click')
    expect(localStorage.getItem('coach_tips')).toBe('1')
  })
})

describe('Today: note before the workout', () => {
  const base = {
    'GET /api/programs': () => json([PROGRAM]),
    'GET /api/workouts': () => json({ items: [] }),
  }

  it('shows the note for the next program', async () => {
    const mock = mockApi({ ...base, 'GET /api/coach/status': () => json({ enabled: true }), 'GET /api/coach/pre-workout': () => json(PRE) })
    const wrapper = mount(ProgramPicker, { global })
    await flushPromises()
    const note = wrapper.find('[data-testid="coach-pre-workout"]')
    expect(note.text()).toContain('BEFORE THE WORKOUT')
    expect(note.text()).toContain(PRE.text)
    expect(note.find('button').exists()).toBe(false)
    expect(mock.calls.find((c) => c.path === '/api/coach/pre-workout')).toBeDefined()
  })

  it('shows nothing on 204', async () => {
    mockApi({ ...base, 'GET /api/coach/status': () => json({ enabled: true }), 'GET /api/coach/pre-workout': () => noContent() })
    const wrapper = mount(ProgramPicker, { global })
    await flushPromises()
    expect(wrapper.find('[data-testid="coach-pre-workout"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="coach-slot"]').exists()).toBe(false)
  })

  it('asks for nothing but the status when the coach is off', async () => {
    const mock = mockApi({ ...base, 'GET /api/coach/status': () => json({ enabled: false }), 'GET /api/coach/pre-workout': () => json(PRE) })
    const wrapper = mount(ProgramPicker, { global })
    await flushPromises()
    expect(wrapper.find('[data-testid="coach-pre-workout"]').exists()).toBe(false)
    expect(mock.calls.filter((c) => c.path.startsWith('/api/coach')).map((c) => c.path)).toEqual(['/api/coach/status'])
  })
})

describe('Progress feed: review of a workout', () => {
  const card = (expanded: boolean) => mount(WorkoutCard, { global, props: { workout: WORKOUT, expanded, programName: 'Day 1' } })

  it('fetches the review lazily on expand and shows it with a badge', async () => {
    const mock = mockApi({ 'GET /api/coach/status': () => json({ enabled: true }), 'GET /api/coach/workouts/w1/review': () => json(REVIEW) })
    const wrapper = card(false)
    await flushPromises()
    expect(mock.calls).toHaveLength(0)
    expect(wrapper.find('[data-testid="review-badge"]').exists()).toBe(false)
    await wrapper.setProps({ expanded: true })
    await flushPromises()
    expect(wrapper.find('[data-testid="review-badge"]').text()).toBe('review')
    expect(wrapper.find('[data-testid="history-review"]').text()).toContain('Bench: 12 reps')
  })

  it('shows the badge from has_review without any request', async () => {
    const mock = mockApi({ 'GET /api/coach/status': () => json({ enabled: true }) })
    const wrapper = mount(WorkoutCard, { global, props: { workout: { ...WORKOUT, has_review: true }, expanded: false, programName: 'Day 1' } })
    await flushPromises()
    expect(wrapper.find('[data-testid="review-badge"]').exists()).toBe(true)
    expect(mock.calls.filter((c) => c.path.includes('/review'))).toHaveLength(0)
  })

  it('no badge when has_review is false or the field is missing (old server)', async () => {
    mockApi({ 'GET /api/coach/status': () => json({ enabled: true }) })
    const off = mount(WorkoutCard, { global, props: { workout: { ...WORKOUT, has_review: false }, expanded: false, programName: 'Day 1' } })
    const missing = mount(WorkoutCard, { global, props: { workout: WORKOUT, expanded: false, programName: 'Day 1' } })
    await flushPromises()
    expect(off.find('[data-testid="review-badge"]').exists()).toBe(false)
    expect(missing.find('[data-testid="review-badge"]').exists()).toBe(false)
  })

  it('no badge when the server has the coach off', async () => {
    mockApi({ 'GET /api/coach/status': () => json({ enabled: false }) })
    const coach = useCoachStore()
    await coach.ensureStatus()
    const wrapper = mount(WorkoutCard, { global, props: { workout: { ...WORKOUT, has_review: true }, expanded: false, programName: 'Day 1' } })
    await flushPromises()
    expect(wrapper.find('[data-testid="review-badge"]').exists()).toBe(false)
  })

  it('no longer reads or writes the localStorage review-id hack', async () => {
    localStorage.setItem('coach_review_ids', JSON.stringify(['w1']))
    mockApi({ 'GET /api/coach/status': () => json({ enabled: true }) })
    const coach = useCoachStore()
    await coach.ensureStatus()
    expect(coach.hasReview('w1')).toBe(false)
    expect(localStorage.getItem('coach_review_ids')).toBeNull()
  })

  it('shows neither badge nor review on 404', async () => {
    mockApi({ 'GET /api/coach/status': () => json({ enabled: true }), 'GET /api/coach/workouts/w1/review': () => json({ detail: 'x' }, 404) })
    const wrapper = card(true)
    await flushPromises()
    expect(wrapper.find('[data-testid="review-badge"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="history-review"]').exists()).toBe(false)
  })

  it('does not look anything up when the coach is off', async () => {
    const mock = mockApi({ 'GET /api/coach/status': () => json({ enabled: false }), 'GET /api/coach/workouts/w1/review': () => json(REVIEW) })
    const wrapper = card(true)
    await flushPromises()
    expect(wrapper.find('[data-testid="history-review"]').exists()).toBe(false)
    expect(mock.calls.filter((c) => c.path.includes('/review'))).toHaveLength(0)
    expect(useCoachStore().hasReview('w1')).toBe(false)
  })
})
