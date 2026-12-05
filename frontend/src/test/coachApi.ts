import { vi } from 'vitest'

// Minimal routed fetch mock for coach tests. Handlers are matched on
// "METHOD /path" (query string ignored); anything unmatched is a 404.
export type Handler = (body: unknown, url: string) => Response | Promise<Response>

export function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

// outcome = the server's X-Coach-Outcome hint on a 204
export function noContent(outcome?: string): Response {
  return new Response(null, { status: 204, headers: outcome ? { 'X-Coach-Outcome': outcome } : undefined })
}

export interface ApiMock {
  calls: Array<{ method: string; path: string; body: unknown }>
  count(prefix: string, method?: string): number
}

export function mockApi(routes: Record<string, Handler>): ApiMock {
  const mock: ApiMock = {
    calls: [],
    count: (prefix, method) => mock.calls.filter((c) => c.path.startsWith(prefix) && (!method || c.method === method)).length,
  }
  vi.mocked(fetch).mockImplementation(async (input, init) => {
    const url = String(input)
    const path = url.split('?')[0]
    const method = (init?.method ?? 'GET').toUpperCase()
    const body = typeof init?.body === 'string' ? JSON.parse(init.body) : undefined
    mock.calls.push({ method, path, body })
    const handler = routes[`${method} ${path}`]
    if (!handler) return json({ detail: 'not found' }, 404)
    const signal = init?.signal
    const result = handler(body, url)
    if (!signal) return result
    return await new Promise<Response>((resolve, reject) => {
      signal.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')))
      Promise.resolve(result).then(resolve, reject)
    })
  })
  return mock
}

export const QUESTION = {
  id: 'm1',
  workout_id: 'w1',
  program_id: 'p1',
  kind: 'question',
  role: 'coach',
  text: '75 × 12 at RPE 8 — there is room. Third set: 77.5 or hold 75?',
  options: [
    { label: '77.5 → set 2', action: { type: 'prefill', exercise_id: 'bench', weight_kg: 77.5, reps: 10 } },
    { label: 'Hold 75', action: null },
  ],
  chosen_option: null,
  created_at: '2026-12-05T11:00:00',
}

export const TIP = { ...QUESTION, id: 'm2', kind: 'tip', text: 'Good pace. Keep the rest to two minutes.', options: [] }

export const REVIEW = {
  id: 'r1',
  workout_id: 'w1',
  bullets: [
    { type: 'good', text: 'Bench: 12 reps on every working set.' },
    { type: 'warn', text: 'Curls: last set dropped to 7 reps.' },
    { type: 'next', text: 'Next time: bench 77.5.' },
  ],
  feel: null,
  created_at: '2026-12-05T12:00:00',
}
