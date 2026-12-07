import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import i18n from '@/plugins/i18n'
import ActiveWorkout from './ActiveWorkout.vue'
import { useWorkoutsStore } from '@/stores/workouts'
import { useCoachStore } from '@/stores/coach'
import { json, mockApi, noContent, QUESTION, REVIEW, TIP, type ApiMock, type Handler } from '@/test/coachApi'

const BENCH = {
  id: 'bench', name: 'Bench Press', muscle_group: 'Chest', equipment: 'Barbell',
  is_custom: false, is_assisted: false, name_ru: null, gif_url: null,
}
const PROGRAM = {
  id: 'p1', name: 'Day 1', created_at: '2026-11-01T10:00:00', rest_timer_disabled: false,
  exercises: [{
    id: 'pe1', program_id: 'p1', exercise_id: 'bench', superset_group: null, order: 1, exercise: BENCH,
    sets: [1, 2, 3].map((n) => ({
      id: `ps${n}`, program_exercise_id: 'pe1', set_number: n, target_reps: 10, target_weight_kg: 60, is_warmup: false,
    })),
  }],
}

let sets = 0

function routes(extra: Record<string, Handler> = {}): Record<string, Handler> {
  return {
    'GET /api/settings/rest_timer_seconds': () => json({ value: '90' }),
    'GET /api/programs/p1': () => json(PROGRAM),
    'POST /api/workouts/w1/sets': (body) => json({
      id: `s${++sets}`, workout_id: 'w1', logged_at: '2026-12-05T11:00:00', rpe: null, rest_seconds: null,
      superset_group: null, ...(body as object),
    }),
    'PATCH /api/workouts/w1/complete': () => json({ id: 'w1', program_id: 'p1', completed_at: '2026-12-05T12:00:00', sets: [] }),
    'GET /api/workouts': () => json({ items: [] }),
    ...extra,
  }
}

async function mountWorkout(api: Record<string, Handler>): Promise<{ wrapper: VueWrapper; mock: ApiMock }> {
  const mock = mockApi(api)
  const workouts = useWorkoutsStore()
  workouts.activeWorkout = {
    id: 'w1', program_id: 'p1', program_version: 1, started_at: '2026-12-05T11:00:00', completed_at: null, sets: [],
  }
  workouts.preFill = {}
  const wrapper = mount(ActiveWorkout, { global: { plugins: [i18n] }, attachTo: document.body })
  await flushPromises()
  return { wrapper, mock }
}

const find = (wrapper: VueWrapper, id: string) => wrapper.find(`[data-testid="${id}"]`)

async function logSet(wrapper: VueWrapper) {
  await find(wrapper, 'record-btn').trigger('click')
  await flushPromises()
}

beforeEach(() => {
  setActivePinia(createPinia())
  sets = 0
  i18n.global.locale.value = 'en'
})

describe('ActiveWorkout with the coach off on the server', () => {
  it('sends only the status request and renders nothing of the coach', async () => {
    const { wrapper, mock } = await mountWorkout(routes({
      'GET /api/coach/status': () => json({ enabled: false }),
      'POST /api/coach/workouts/w1/tip': () => json(TIP),
    }))
    await logSet(wrapper)
    expect(find(wrapper, 'rest-screen').exists()).toBe(true)
    expect(find(wrapper, 'coach-slot').exists()).toBe(false)
    expect(find(wrapper, 'coach-card').exists()).toBe(false)
    expect(find(wrapper, 'coach-thinking').exists()).toBe(false)
    expect(mock.calls.filter((c) => c.path.startsWith('/api/coach')).map((c) => c.path)).toEqual(['/api/coach/status'])
    wrapper.unmount()
  })

  it.each([
    ['silent', 'Coach: no notes'],
    ['error', 'Coach unavailable right now'],
    ['limit', 'Coach: tip limit for this workout reached'],
  ])('replaces "thinking" with a quiet line on a %s 204', async (outcome, text) => {
    const { wrapper } = await mountWorkout(routes({
      'GET /api/coach/status': () => json({ enabled: true }),
      'POST /api/coach/workouts/w1/tip': () => noContent(outcome),
    }))
    await logSet(wrapper)
    expect(find(wrapper, 'coach-thinking').exists()).toBe(false)
    expect(find(wrapper, 'coach-note').text()).toBe(text)
    expect(find(wrapper, 'coach-card').exists()).toBe(false)
    expect(find(wrapper, 'rest-skip').exists()).toBe(true)
    wrapper.unmount()
  })

  it('shows an "on plan" ack as a quiet line, not as a card', async () => {
    const { wrapper } = await mountWorkout(routes({
      'GET /api/coach/status': () => json({ enabled: true }),
      'POST /api/coach/workouts/w1/tip': () => json({ ...TIP, kind: 'ack', text: 'RPE 8 fits the plan, same weight next set.' }),
    }))
    await logSet(wrapper)
    expect(find(wrapper, 'coach-ack').text()).toBe('Coach: RPE 8 fits the plan, same weight next set.')
    expect(find(wrapper, 'coach-card').exists()).toBe(false)
    expect(find(wrapper, 'coach-thinking').exists()).toBe(false)
    wrapper.unmount()
  })

  it('shows no line at all for a disabled 204', async () => {
    const { wrapper } = await mountWorkout(routes({
      'GET /api/coach/status': () => json({ enabled: true }),
      'POST /api/coach/workouts/w1/tip': () => noContent('disabled'),
    }))
    await logSet(wrapper)
    expect(find(wrapper, 'coach-thinking').exists()).toBe(false)
    expect(find(wrapper, 'coach-note').exists()).toBe(false)
    expect(find(wrapper, 'coach-slot').exists()).toBe(false)
    wrapper.unmount()
  })

  it('shows the Russian line', async () => {
    i18n.global.locale.value = 'ru'
    const { wrapper } = await mountWorkout(routes({
      'GET /api/coach/status': () => json({ enabled: true }),
      'POST /api/coach/workouts/w1/tip': () => noContent('silent'),
    }))
    await logSet(wrapper)
    expect(find(wrapper, 'coach-note').text()).toBe('Тренер: замечаний нет')
    wrapper.unmount()
  })

  it('saves and closes the workout like before', async () => {
    const { wrapper, mock } = await mountWorkout(routes({ 'GET /api/coach/status': () => json({ enabled: false }) }))
    await logSet(wrapper)
    await find(wrapper, 'finish-btn').trigger('click')
    await flushPromises()
    await find(wrapper, 'summary-confirm').trigger('click')
    await flushPromises()
    expect(find(wrapper, 'workout-summary').exists()).toBe(false)
    expect(useWorkoutsStore().activeWorkout).toBeNull()
    expect(mock.count('/api/coach/workouts')).toBe(0)
    wrapper.unmount()
  })
})

describe('ActiveWorkout with the coach on', () => {
  const on = { 'GET /api/coach/status': () => json({ enabled: true }) }

  it('says nothing for a 204 tip', async () => {
    const { wrapper } = await mountWorkout(routes({ ...on, 'POST /api/coach/workouts/w1/tip': () => noContent() }))
    await logSet(wrapper)
    expect(find(wrapper, 'rest-screen').exists()).toBe(true)
    expect(find(wrapper, 'coach-card').exists()).toBe(false)
    expect(find(wrapper, 'coach-slot').exists()).toBe(false)
    wrapper.unmount()
  })

  it('asks for a tip about the logged set when the rest starts and shows a plain tip', async () => {
    const { wrapper, mock } = await mountWorkout(routes({ ...on, 'POST /api/coach/workouts/w1/tip': () => json(TIP) }))
    await logSet(wrapper)
    expect(mock.calls.find((c) => c.path.endsWith('/tip'))?.body).toEqual({ exercise_id: 'bench', last_set_id: 's1' })
    expect(find(wrapper, 'coach-card').text()).toContain(TIP.text)
    expect(find(wrapper, 'coach-option-0').exists()).toBe(false)
    await find(wrapper, 'coach-hide').trigger('click')
    expect(find(wrapper, 'coach-card').exists()).toBe(false)
    wrapper.unmount()
  })

  it('a chosen option fills the next set and does not record anything', async () => {
    const { wrapper, mock } = await mountWorkout(routes({
      ...on,
      'POST /api/coach/workouts/w1/tip': () => json(QUESTION),
      'POST /api/coach/messages/m1/reply': () => json({ reply: {}, coach_reply: null }),
    }))
    await logSet(wrapper)
    expect(find(wrapper, 'coach-card').text()).toContain('COACH · QUESTION')
    await find(wrapper, 'coach-option-0').trigger('click')
    await flushPromises()
    expect(mock.count('/api/workouts/w1/sets', 'POST')).toBe(1)
    expect(useWorkoutsStore().draftOverrides.bench).toEqual({ weight_kg: 77.5, reps: 10 })
    // The rest is still running and untouched.
    expect(find(wrapper, 'rest-screen').exists()).toBe(true)
    await find(wrapper, 'rest-skip').trigger('click')
    await flushPromises()
    expect((find(wrapper, 'weight-input').element as HTMLInputElement).value).toBe('77.5')
    expect((find(wrapper, 'reps-input').element as HTMLInputElement).value).toBe('10')
    expect(mock.count('/api/workouts/w1/sets', 'POST')).toBe(1)
    wrapper.unmount()
  })

  it('answers in own words and shows the coach reply', async () => {
    const { wrapper, mock } = await mountWorkout(routes({
      ...on,
      'POST /api/coach/workouts/w1/tip': () => json(QUESTION),
      'POST /api/coach/messages/m1/reply': () => json({
        reply: {},
        coach_reply: { id: 'm9', kind: 'reply', role: 'coach', text: 'Then hold 75.' },
      }),
    }))
    await logSet(wrapper)
    await find(wrapper, 'coach-input').setValue('shoulder is tight')
    await wrapper.find('form').trigger('submit')
    await flushPromises()
    expect(mock.calls.filter((c) => c.path.endsWith('/reply')).map((c) => c.body)).toEqual([{ text: 'shoulder is tight' }])
    expect(find(wrapper, 'coach-reply').text()).toBe('Then hold 75.')
    expect(find(wrapper, 'coach-option-0').exists()).toBe(false)
    wrapper.unmount()
  })

  it('keeps advice that arrives after the rest as a line on the focus screen, until the next set', async () => {
    let release: (res: Response) => void = () => {}
    const { wrapper } = await mountWorkout(routes({
      ...on,
      'POST /api/coach/workouts/w1/tip': () => new Promise<Response>((resolve) => { release = resolve }),
    }))
    await logSet(wrapper)
    expect(find(wrapper, 'coach-thinking').exists()).toBe(true)
    expect(find(wrapper, 'coach-card').exists()).toBe(false)
    await find(wrapper, 'rest-skip').trigger('click')
    expect(find(wrapper, 'coach-thinking').exists()).toBe(false)
    release(json(TIP))
    await flushPromises()
    const tail = find(wrapper, 'coach-card')
    expect(tail.attributes('data-variant')).toBe('tail')
    expect(find(wrapper, 'record-btn').exists()).toBe(true)
    await logSet(wrapper)
    // A new set replaces the old advice (and asks again).
    expect(useCoachStore().tip).toBeNull()
    wrapper.unmount()
  })

  it('a rest that ends with the card unanswered leaves the question with its buttons on the focus screen', async () => {
    const { wrapper } = await mountWorkout(routes({ ...on, 'POST /api/coach/workouts/w1/tip': () => json(QUESTION) }))
    await logSet(wrapper)
    await find(wrapper, 'rest-skip').trigger('click')
    expect(find(wrapper, 'coach-card').attributes('data-variant')).toBe('tail')
    expect(find(wrapper, 'coach-option-0').exists()).toBe(true)
    expect(find(wrapper, 'coach-input').exists()).toBe(false)
    wrapper.unmount()
  })

  it('does not ask for tips when they are switched off in the profile', async () => {
    const { wrapper, mock } = await mountWorkout(routes({ ...on, 'POST /api/coach/workouts/w1/tip': () => json(TIP) }))
    useCoachStore().setTipsOn(false)
    await logSet(wrapper)
    expect(mock.count('/api/coach/workouts/w1/tip')).toBe(0)
    expect(find(wrapper, 'coach-slot').exists()).toBe(false)
    wrapper.unmount()
  })

  it('after saving shows the summary as saved, a skeleton, then the review and the feel buttons', async () => {
    let release: () => void = () => {}
    const gate = new Promise<void>((resolve) => { release = resolve })
    const { wrapper, mock } = await mountWorkout(routes({
      ...on,
      'POST /api/coach/workouts/w1/tip': () => noContent(),
      'POST /api/coach/workouts/w1/review': async () => { await gate; return json(REVIEW) },
      'PUT /api/coach/workouts/w1/review/feel': (body) => json({ ...REVIEW, feel: (body as { feel: string }).feel }),
    }))
    await logSet(wrapper)
    await find(wrapper, 'finish-btn').trigger('click')
    await flushPromises()
    await find(wrapper, 'summary-confirm').trigger('click')
    await flushPromises()

    // Saved, still open, review loading.
    expect(find(wrapper, 'workout-summary').text()).toContain('Workout saved')
    expect(find(wrapper, 'summary-confirm').exists()).toBe(false)
    expect(find(wrapper, 'coach-review-loading').exists()).toBe(true)
    expect(mock.count('/api/coach/workouts/w1/review', 'POST')).toBe(1)

    release()
    await flushPromises()
    expect(find(wrapper, 'coach-review-loading').exists()).toBe(false)
    const bullets = wrapper.findAll('[data-testid="coach-bullet"]')
    expect(bullets.map((b) => b.attributes('data-type'))).toEqual(['good', 'warn', 'next'])
    expect(bullets[0].text()).toContain('Bench: 12 reps')

    await find(wrapper, 'coach-feel-ok').trigger('click')
    await flushPromises()
    expect(mock.calls.at(-1)).toMatchObject({ method: 'PUT', path: '/api/coach/workouts/w1/review/feel', body: { feel: 'ok' } })
    expect(find(wrapper, 'coach-feel-ok').attributes('aria-checked')).toBe('true')
    expect(find(wrapper, 'coach-feel-more').attributes('aria-checked')).toBe('false')

    await find(wrapper, 'summary-close').trigger('click')
    expect(find(wrapper, 'workout-summary').exists()).toBe(false)
    expect(useWorkoutsStore().activeWorkout).toBeNull()
    wrapper.unmount()
  })

  it('a 204 review leaves just the saved state and the Close button', async () => {
    const { wrapper } = await mountWorkout(routes({
      ...on,
      'POST /api/coach/workouts/w1/tip': () => noContent(),
      'POST /api/coach/workouts/w1/review': () => noContent(),
    }))
    await logSet(wrapper)
    await find(wrapper, 'finish-btn').trigger('click')
    await flushPromises()
    await find(wrapper, 'summary-confirm').trigger('click')
    await flushPromises()
    expect(find(wrapper, 'workout-summary').text()).toContain('Workout saved')
    expect(find(wrapper, 'coach-review-loading').exists()).toBe(false)
    expect(find(wrapper, 'coach-review').exists()).toBe(false)
    expect(find(wrapper, 'summary-close').exists()).toBe(true)
    wrapper.unmount()
  })

  it('closes right after saving when the review switch is off', async () => {
    const { wrapper, mock } = await mountWorkout(routes({ ...on, 'POST /api/coach/workouts/w1/tip': () => noContent() }))
    useCoachStore().setReviewOn(false)
    await logSet(wrapper)
    await find(wrapper, 'finish-btn').trigger('click')
    await flushPromises()
    await find(wrapper, 'summary-confirm').trigger('click')
    await flushPromises()
    expect(find(wrapper, 'workout-summary').exists()).toBe(false)
    expect(mock.count('/api/coach/workouts/w1/review')).toBe(0)
    wrapper.unmount()
  })
})
