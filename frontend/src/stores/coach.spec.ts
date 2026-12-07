import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { COACH_TIMEOUT_MS, useCoachStore } from '@/stores/coach'
import { useWorkoutsStore } from '@/stores/workouts'
import { json, mockApi, noContent, QUESTION, REVIEW, TIP } from '@/test/coachApi'

const TIP_ARGS = { workoutId: 'w1', lastSetId: 's1', exerciseId: 'bench' }

beforeEach(() => {
  setActivePinia(createPinia())
})

afterEach(() => {
  vi.useRealTimers()
})

describe('coach disabled on the server', () => {
  it('asks for the status once and sends nothing else', async () => {
    const api = mockApi({ 'GET /api/coach/status': () => json({ enabled: false }) })
    const coach = useCoachStore()
    await coach.requestTip(TIP_ARGS)
    await coach.requestTip(TIP_ARGS)
    await coach.loadPreWorkout('p1')
    await coach.requestReview('w1')
    expect(await coach.fetchReview('w1')).toBeNull()
    expect(api.calls.map((c) => c.path)).toEqual(['/api/coach/status'])
    expect(coach.showRestCard).toBe(false)
    expect(coach.reviewState).toBe('none')
  })

  it('treats a failed status lookup as off and retries on the next call', async () => {
    mockApi({})
    const coach = useCoachStore()
    await coach.ensureStatus()
    expect(coach.enabled).toBeNull()
    expect(coach.active).toBe(false)
    const api = mockApi({ 'GET /api/coach/status': () => json({ enabled: true }) })
    await coach.ensureStatus()
    expect(coach.enabled).toBe(true)
    expect(api.count('/api/coach/status')).toBe(1)
  })
})

describe('tips', () => {
  const status = { 'GET /api/coach/status': () => json({ enabled: true }) }

  it('stays empty on 204', async () => {
    mockApi({ ...status, 'POST /api/coach/workouts/w1/tip': () => noContent() })
    const coach = useCoachStore()
    await coach.requestTip(TIP_ARGS)
    expect(coach.tip).toBeNull()
    expect(coach.thinking).toBe(false)
    expect(coach.showRestCard).toBe(false)
  })

  it.each([
    ['silent', 'silent'],
    ['error', 'error'],
    ['limit', 'limit'],
  ])('keeps the X-Coach-Outcome %s of a 204 as a quiet note', async (outcome, note) => {
    mockApi({ ...status, 'POST /api/coach/workouts/w1/tip': () => noContent(outcome) })
    const coach = useCoachStore()
    await coach.requestTip(TIP_ARGS)
    expect(coach.tip).toBeNull()
    expect(coach.tipNote).toBe(note)
    expect(coach.showRestCard).toBe(true)
    coach.resetTip()
    expect(coach.tipNote).toBeNull()
  })

  it('shows nothing for a disabled 204, a 204 without the header, or a 200', async () => {
    const coach = useCoachStore()
    for (const res of [() => noContent('disabled'), () => noContent(), () => json(TIP)]) {
      mockApi({ ...status, 'POST /api/coach/workouts/w1/tip': res })
      await coach.requestTip(TIP_ARGS)
      expect(coach.tipNote).toBeNull()
    }
    expect(coach.showRestCard).toBe(true) // the 200 tip itself
    coach.resetTip()
    expect(coach.showRestCard).toBe(false)
  })

  it('treats an HTTP error as unavailable', async () => {
    mockApi({ ...status, 'POST /api/coach/workouts/w1/tip': () => json({ detail: 'x' }, 500) })
    const coach = useCoachStore()
    await coach.requestTip(TIP_ARGS)
    expect(coach.tipNote).toBe('error')
  })

  it('keeps the card of a 200 tip and sends the exercise', async () => {
    const api = mockApi({ ...status, 'POST /api/coach/workouts/w1/tip': () => json(TIP) })
    const coach = useCoachStore()
    await coach.requestTip(TIP_ARGS)
    expect(coach.tip?.text).toBe(TIP.text)
    expect(coach.showRestCard).toBe(true)
    expect(api.calls.at(-1)?.body).toEqual({ exercise_id: 'bench', last_set_id: 's1' })
  })

  it('sends the group instead of the exercise for a superset', async () => {
    const api = mockApi({ ...status, 'POST /api/coach/workouts/w1/tip': () => noContent() })
    await useCoachStore().requestTip({ ...TIP_ARGS, exerciseId: 'a1', supersetGroup: 'gA' })
    expect(api.calls.at(-1)?.body).toEqual({ superset_group: 'gA', last_set_id: 's1' })
  })

  it('shows only a quiet "thinking" state while waiting and gives up after the timeout', async () => {
    vi.useFakeTimers()
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {})
    mockApi({ ...status, 'POST /api/coach/workouts/w1/tip': () => new Promise<Response>(() => {}) })
    const coach = useCoachStore()
    const pending = coach.requestTip(TIP_ARGS)
    await vi.advanceTimersByTimeAsync(10)
    expect(coach.thinking).toBe(true)
    await vi.advanceTimersByTimeAsync(COACH_TIMEOUT_MS + 10)
    await pending
    expect(coach.thinking).toBe(false)
    expect(coach.tip).toBeNull()
    expect(coach.tipNote).toBe('error') // own timeout = unavailable
    expect(warn).toHaveBeenCalled()
  })

  it('drops a late answer to an out-of-date request', async () => {
    let release: (res: Response) => void = () => {}
    mockApi({ ...status, 'POST /api/coach/workouts/w1/tip': () => new Promise<Response>((r) => { release = r }) })
    const coach = useCoachStore()
    const pending = coach.requestTip(TIP_ARGS)
    await vi.waitFor(() => expect(coach.thinking).toBe(true))
    coach.resetTip()
    release(json(TIP))
    await pending
    expect(coach.tip).toBeNull()
  })

  it('does not ask at all when tips are switched off', async () => {
    const api = mockApi({ ...status, 'POST /api/coach/workouts/w1/tip': () => json(TIP) })
    const coach = useCoachStore()
    coach.setTipsOn(false)
    await coach.requestTip(TIP_ARGS)
    expect(api.calls).toHaveLength(0)
    expect(localStorage.getItem('coach_tips')).toBe('0')
  })
})

describe('answers', () => {
  const routes = {
    'GET /api/coach/status': () => json({ enabled: true }),
    'POST /api/coach/workouts/w1/tip': () => json(QUESTION),
  }

  it('fills the next set on a prefill option and records nothing', async () => {
    const api = mockApi({ ...routes, 'POST /api/coach/messages/m1/reply': () => json({ reply: {}, coach_reply: null }) })
    const coach = useCoachStore()
    const workouts = useWorkoutsStore()
    await coach.requestTip(TIP_ARGS)
    await coach.replyOption(0)
    expect(workouts.draftOverrides).toEqual({ bench: { weight_kg: 77.5, reps: 10 } })
    expect(api.calls.at(-1)).toMatchObject({ path: '/api/coach/messages/m1/reply', body: { option_index: 0 } })
    expect(api.calls.some((c) => c.path.includes('/sets'))).toBe(false)
    expect(coach.choice).toBe(0)
  })

  it('an option without an action fills nothing', async () => {
    mockApi({ ...routes, 'POST /api/coach/messages/m1/reply': () => json({ reply: {}, coach_reply: null }) })
    const coach = useCoachStore()
    await coach.requestTip(TIP_ARGS)
    await coach.replyOption(1)
    expect(useWorkoutsStore().draftOverrides).toEqual({})
  })

  it('shows the coach reply to a typed answer', async () => {
    const api = mockApi({
      ...routes,
      'POST /api/coach/messages/m1/reply': () => json({
        reply: { role: 'user', text: 'elbow hurts' },
        coach_reply: { id: 'm3', role: 'coach', kind: 'reply', text: 'Then hold 75 and skip the last set.' },
      }),
    })
    const coach = useCoachStore()
    await coach.requestTip(TIP_ARGS)
    await coach.replyText('  elbow hurts ')
    expect(api.calls.at(-1)?.body).toEqual({ text: 'elbow hurts' })
    expect(coach.userText).toBe('elbow hurts')
    expect(coach.coachReply?.text).toBe('Then hold 75 and skip the last set.')
  })

  it('a prefill button under the coach reply fills the next set once, without an API call', async () => {
    const api = mockApi({
      ...routes,
      'POST /api/coach/messages/m1/reply': () => json({
        reply: { role: 'user', text: 'easy' },
        coach_reply: {
          id: 'm3', role: 'coach', kind: 'reply', text: 'Then 82.5 next set.',
          options: [{ label: '82.5 x 10', action: { type: 'prefill', exercise_id: 'bench', weight_kg: 82.5, reps: 10 } }],
        },
      }),
    })
    const coach = useCoachStore()
    await coach.requestTip(TIP_ARGS)
    await coach.replyText('easy')
    const calls = api.calls.length
    coach.applyReplyOption(0)
    coach.applyReplyOption(0)
    expect(coach.replyChoice).toBe(0)
    expect(useWorkoutsStore().draftOverrides).toEqual({ bench: { weight_kg: 82.5, reps: 10 } })
    expect(api.calls.length).toBe(calls)
    coach.resetTip()
    expect(coach.replyChoice).toBeNull()
  })

  it('a silent coach (coach_reply null) leaves only the user line', async () => {
    mockApi({ ...routes, 'POST /api/coach/messages/m1/reply': () => json({ reply: { text: 'ok' }, coach_reply: null }) })
    const coach = useCoachStore()
    await coach.requestTip(TIP_ARGS)
    await coach.replyText('ok')
    expect(coach.userText).toBe('ok')
    expect(coach.coachReply).toBeNull()
  })

  it('survives a failed reply without throwing', async () => {
    vi.spyOn(console, 'warn').mockImplementation(() => {})
    mockApi({ ...routes, 'POST /api/coach/messages/m1/reply': () => json({ detail: 'x' }, 500) })
    const coach = useCoachStore()
    await coach.requestTip(TIP_ARGS)
    await coach.replyText('hello')
    expect(coach.userText).toBeNull()
  })
})

describe('review', () => {
  const status = { 'GET /api/coach/status': () => json({ enabled: true }) }

  it('loads, then keeps the feel the owner picked', async () => {
    let release: () => void = () => {}
    const gate = new Promise<void>((resolve) => { release = resolve })
    const api = mockApi({
      ...status,
      'POST /api/coach/workouts/w1/review': async () => { await gate; return json(REVIEW) },
      'PUT /api/coach/workouts/w1/review/feel': (body) => json({ ...REVIEW, feel: (body as { feel: string }).feel }),
    })
    const coach = useCoachStore()
    const pending = coach.requestReview('w1')
    await vi.waitFor(() => expect(coach.reviewState).toBe('loading'))
    release()
    await pending
    expect(coach.reviewState).toBe('ready')
    expect(coach.review?.bullets).toHaveLength(3)
    await coach.setFeel('w1', 'drained')
    expect(coach.review?.feel).toBe('drained')
    expect(api.calls.at(-1)).toMatchObject({ method: 'PUT', body: { feel: 'drained' } })
    expect(coach.hasReview('w1')).toBe(true)
  })

  it('204 means no review card', async () => {
    mockApi({ ...status, 'POST /api/coach/workouts/w1/review': () => noContent() })
    const coach = useCoachStore()
    await coach.requestReview('w1')
    expect(coach.reviewState).toBe('none')
    expect(coach.review).toBeNull()
  })

  it('does not ask when the review switch is off', async () => {
    const api = mockApi({ ...status, 'POST /api/coach/workouts/w1/review': () => json(REVIEW) })
    const coach = useCoachStore()
    coach.setReviewOn(false)
    await coach.requestReview('w1')
    expect(coach.reviewState).toBe('none')
    expect(api.count('/api/coach/workouts', 'POST')).toBe(0)
  })

  it('reverts the highlighted feel when saving it fails', async () => {
    vi.spyOn(console, 'warn').mockImplementation(() => {})
    mockApi({
      ...status,
      'POST /api/coach/workouts/w1/review': () => json({ ...REVIEW, feel: 'ok' }),
      'PUT /api/coach/workouts/w1/review/feel': () => json({ detail: 'x' }, 500),
    })
    const coach = useCoachStore()
    await coach.requestReview('w1')
    await coach.setFeel('w1', 'more')
    expect(coach.review?.feel).toBe('ok')
  })

  it('looks a review up lazily for the feed: 200 is cached, 404 means none', async () => {
    const api = mockApi({
      ...status,
      'GET /api/coach/workouts/w1/review': () => json(REVIEW),
      'GET /api/coach/workouts/w2/review': () => json({ detail: 'none' }, 404),
    })
    const coach = useCoachStore()
    expect((await coach.fetchReview('w1'))?.id).toBe('r1')
    expect(await coach.fetchReview('w1')).not.toBeNull()
    expect(await coach.fetchReview('w2')).toBeNull()
    expect(api.count('/api/coach/workouts/w1/review')).toBe(1)
    expect(coach.hasReview('w1')).toBe(true)
    expect(coach.hasReview('w2')).toBe(false)
  })
})

describe('pre-workout note', () => {
  it('is fetched once per program, 204 included', async () => {
    const api = mockApi({
      'GET /api/coach/status': () => json({ enabled: true }),
      'GET /api/coach/pre-workout': () => noContent(),
    })
    const coach = useCoachStore()
    await coach.loadPreWorkout('p1')
    await coach.loadPreWorkout('p1')
    expect(api.count('/api/coach/pre-workout')).toBe(1)
    expect(coach.preWorkout.p1).toBeNull()
  })
})
