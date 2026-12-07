import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { apiFetch } from '@/lib/apiFetch'
import { useWorkoutsStore } from '@/stores/workouts'
import type { CoachFeel, CoachMessage, CoachReview } from '@/types'

const TIPS_KEY = 'coach_tips'
const REVIEW_KEY = 'coach_review'
// Retired: the "has a review" badge now comes from the server (`has_review` on the workout list).
const LEGACY_REVIEW_IDS_KEY = 'coach_review_ids'
// The model answers in up to ~20 s on the server; never wait longer than this.
export const COACH_TIMEOUT_MS = 25_000

function readFlag(key: string): boolean {
  try {
    return localStorage.getItem(key) !== '0'
  } catch {
    return true
  }
}

function writeFlag(key: string, value: boolean) {
  try {
    localStorage.setItem(key, value ? '1' : '0')
  } catch {
    // storage unavailable — the choice still holds for this session
  }
}

function dropLegacyReviewIds() {
  try {
    localStorage.removeItem(LEGACY_REVIEW_IDS_KEY)
  } catch {
    // storage unavailable — nothing to clean up
  }
}

// Coach requests never throw and never block the workout: any failure is a quiet
// console note and a null result, which the UI reads as "the coach said nothing".
async function coachFetch(url: string, init: RequestInit = {}, signal?: AbortSignal): Promise<Response | null> {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), COACH_TIMEOUT_MS)
  signal?.addEventListener('abort', () => controller.abort())
  try {
    const res = await apiFetch(url, { ...init, signal: controller.signal })
    return res ?? null
  } catch (err) {
    console.warn('[coach]', url, err instanceof Error ? err.name : err)
    return null
  } finally {
    clearTimeout(timer)
  }
}

async function readJson<T>(res: Response | null): Promise<T | null> {
  if (!res || res.status !== 200) return null
  try {
    return (await res.json()) as T
  } catch {
    return null
  }
}

// Why the coach said nothing: the server's X-Coach-Outcome on a 204, or 'error' when
// the request failed / timed out. 'disabled' (and a 204 without the header) shows nothing.
export type TipNote = 'silent' | 'error' | 'limit'

function noteFromResponse(res: Response | null): TipNote | null {
  if (!res) return 'error'
  if (res.status === 204) {
    const outcome = res.headers.get('X-Coach-Outcome')
    return outcome === 'silent' || outcome === 'error' || outcome === 'limit' ? outcome : null
  }
  return res.status === 200 ? null : 'error'
}

export type ReviewState = 'idle' | 'loading' | 'ready' | 'none'

export const useCoachStore = defineStore('coach', () => {
  // null = not known yet (or the request failed); the UI treats it like false.
  const enabled = ref<boolean | null>(null)
  const tipsOn = ref(readFlag(TIPS_KEY))
  const reviewOn = ref(readFlag(REVIEW_KEY))
  let statusPromise: Promise<void> | null = null

  // The tip / question of the current workout.
  const tip = ref<CoachMessage | null>(null)
  const thinking = ref(false)
  const tipNote = ref<TipNote | null>(null)
  const dismissed = ref(false)
  const choice = ref<number | null>(null)
  const userText = ref<string | null>(null)
  const coachReply = ref<CoachMessage | null>(null)
  // Index of the coach-reply option whose prefill was applied (the reply is not a question: no API call).
  const replyChoice = ref<number | null>(null)
  const replying = ref(false)
  let tipSeq = 0
  let tipAbort: AbortController | null = null

  // The review of the workout that has just been saved.
  const reviewState = ref<ReviewState>('idle')
  const review = ref<CoachReview | null>(null)
  let reviewAbort: AbortController | null = null

  // Reviews fetched for the Progress feed / created this session.
  const reviewCache = ref<Record<string, CoachReview | null>>({})
  dropLegacyReviewIds()

  const preWorkout = ref<Record<string, CoachMessage | null>>({})

  const active = computed(() => enabled.value === true)
  const showTip = computed(() => active.value && tip.value !== null && !dismissed.value)
  const showRestCard = computed(() => active.value && (thinking.value || showTip.value || tipNote.value !== null))
  const reviewWanted = computed(() => active.value && reviewOn.value)

  function ensureStatus(): Promise<void> {
    if (enabled.value !== null) return Promise.resolve()
    if (!statusPromise) {
      statusPromise = (async () => {
        const res = await coachFetch('/api/coach/status')
        const data = await readJson<{ enabled: boolean }>(res)
        // A failed lookup stays unknown and is retried on the next call.
        if (data) enabled.value = data.enabled === true
      })().finally(() => {
        statusPromise = null
      })
    }
    return statusPromise
  }

  function setTipsOn(value: boolean) {
    tipsOn.value = value
    writeFlag(TIPS_KEY, value)
    if (!value) resetTip()
  }

  function setReviewOn(value: boolean) {
    reviewOn.value = value
    writeFlag(REVIEW_KEY, value)
  }

  function resetTip() {
    tipSeq++
    tipAbort?.abort()
    tipAbort = null
    tip.value = null
    thinking.value = false
    tipNote.value = null
    dismissed.value = false
    choice.value = null
    userText.value = null
    coachReply.value = null
    replyChoice.value = null
    replying.value = false
  }

  async function requestTip(params: {
    workoutId: string
    lastSetId: string
    exerciseId?: string | null
    supersetGroup?: string | null
  }): Promise<void> {
    resetTip()
    if (!tipsOn.value) return
    await ensureStatus()
    if (!active.value) return
    const seq = ++tipSeq
    const abort = new AbortController()
    tipAbort = abort
    thinking.value = true
    const body = params.supersetGroup
      ? { superset_group: params.supersetGroup, last_set_id: params.lastSetId }
      : { exercise_id: params.exerciseId, last_set_id: params.lastSetId }
    const res = await coachFetch(
      `/api/coach/workouts/${params.workoutId}/tip`,
      { method: 'POST', body: JSON.stringify(body) },
      abort.signal,
    )
    if (seq !== tipSeq) return
    thinking.value = false
    tip.value = await readJson<CoachMessage>(res)
    tipNote.value = tip.value ? null : noteFromResponse(res)
  }

  function dismissTip() {
    dismissed.value = true
  }

  async function replyOption(index: number): Promise<void> {
    const message = tip.value
    if (!message || choice.value !== null) return
    const option = message.options[index]
    if (!option) return
    choice.value = index
    // Only fills the next set's fields; nothing is logged.
    if (option.action?.type === 'prefill') {
      useWorkoutsStore().setDraftOverride(option.action.exercise_id, option.action.weight_kg, option.action.reps)
    }
    await coachFetch(`/api/coach/messages/${message.id}/reply`, {
      method: 'POST',
      body: JSON.stringify({ option_index: index }),
    })
  }

  async function replyText(text: string): Promise<void> {
    const message = tip.value
    const trimmed = text.trim()
    if (!message || !trimmed || replying.value || userText.value !== null) return
    replying.value = true
    const res = await coachFetch(`/api/coach/messages/${message.id}/reply`, {
      method: 'POST',
      body: JSON.stringify({ text: trimmed }),
    })
    replying.value = false
    if (tip.value?.id !== message.id) return
    const data = await readJson<{ reply: CoachMessage; coach_reply: CoachMessage | null }>(res)
    if (!data) return
    userText.value = trimmed
    coachReply.value = data.coach_reply
  }

  // A prefill button under the coach's answer to a free-text reply: fills the next set's fields only.
  function applyReplyOption(index: number): void {
    const option = coachReply.value?.options?.[index]
    if (!option?.action || option.action.type !== 'prefill' || replyChoice.value !== null) return
    replyChoice.value = index
    useWorkoutsStore().setDraftOverride(option.action.exercise_id, option.action.weight_kg, option.action.reps)
  }

  // After "Finish workout" has been saved. 204 / error / timeout => no review card.
  async function requestReview(workoutId: string): Promise<void> {
    reviewAbort?.abort()
    review.value = null
    await ensureStatus()
    if (!reviewWanted.value) {
      reviewState.value = 'none'
      return
    }
    const abort = new AbortController()
    reviewAbort = abort
    reviewState.value = 'loading'
    const res = await coachFetch(`/api/coach/workouts/${workoutId}/review`, { method: 'POST' }, abort.signal)
    if (abort.signal.aborted) return
    const data = await readJson<CoachReview>(res)
    review.value = data
    reviewState.value = data ? 'ready' : 'none'
    if (data) {
      reviewCache.value[workoutId] = data
    }
  }

  function resetReview() {
    reviewAbort?.abort()
    reviewAbort = null
    review.value = null
    reviewState.value = 'idle'
  }

  async function setFeel(workoutId: string, feel: CoachFeel): Promise<void> {
    const target = review.value?.workout_id === workoutId ? review.value : reviewCache.value[workoutId]
    if (!target) return
    const previous = target.feel
    target.feel = feel
    const res = await coachFetch(`/api/coach/workouts/${workoutId}/review/feel`, {
      method: 'PUT',
      body: JSON.stringify({ feel }),
    })
    if (!res || res.status !== 200) target.feel = previous
  }

  // Lazy lookup for the Progress feed: null = there is no review (404).
  async function fetchReview(workoutId: string): Promise<CoachReview | null> {
    if (workoutId in reviewCache.value) return reviewCache.value[workoutId]
    await ensureStatus()
    if (!active.value) return null
    const res = await coachFetch(`/api/coach/workouts/${workoutId}/review`)
    const data = await readJson<CoachReview>(res)
    if (res && (res.status === 200 || res.status === 404)) reviewCache.value[workoutId] = data
    return data
  }

  function hasReview(workoutId: string): boolean {
    return active.value && Boolean(reviewCache.value[workoutId])
  }

  // The "before the workout" note; cached per program for the app session.
  async function loadPreWorkout(programId: string): Promise<void> {
    if (programId in preWorkout.value) return
    await ensureStatus()
    if (!active.value || programId in preWorkout.value) return
    const res = await coachFetch(`/api/coach/pre-workout?program_id=${encodeURIComponent(programId)}`)
    const data = await readJson<CoachMessage>(res)
    if (res && (res.status === 200 || res.status === 204)) preWorkout.value[programId] = data
  }

  return {
    enabled, tipsOn, reviewOn, active, showTip, showRestCard, reviewWanted,
    tip, thinking, tipNote, dismissed, choice, userText, coachReply, replyChoice, replying,
    reviewState, review, preWorkout,
    ensureStatus, setTipsOn, setReviewOn,
    requestTip, resetTip, dismissTip, replyOption, replyText, applyReplyOption,
    requestReview, resetReview, setFeel, fetchReview, hasReview, loadPreWorkout,
  }
})
