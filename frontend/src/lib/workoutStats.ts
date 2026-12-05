import type { Program, Workout, WorkoutSet } from '@/types'

// Pure helpers behind the finish summary, the Today screen and Progress.
// Volume follows the backend report: working sets only (no warm-ups),
// weight × reps, sets without weight or reps are skipped.

export function parseUtc(raw: string): Date {
  return new Date(raw.endsWith('Z') ? raw : raw + 'Z')
}

function isWorking(s: WorkoutSet): boolean {
  return !s.is_warmup
}

export function workingSets(sets: WorkoutSet[]): WorkoutSet[] {
  return sets.filter(isWorking)
}

export function workingVolume(sets: WorkoutSet[]): number {
  let vol = 0
  for (const s of sets) {
    if (s.is_warmup || s.weight_kg === null || s.reps === null) continue
    vol += s.weight_kg * s.reps
  }
  return vol
}

// Percentage change rounded to a whole number; null when there is nothing to compare to.
export function percentChange(current: number, previous: number | null): number | null {
  if (previous === null || previous <= 0) return null
  return Math.round(((current - previous) / previous) * 100)
}

export interface RecordHit {
  exerciseId: string
  weight: number
  reps: number | null
  previous: number
}

// Best working set per exercise (ties: more reps). Heaviest wins, except for
// assisted exercises, where less assistance (a lower weight) is the better set.
export function bestSets(
  sets: WorkoutSet[],
  assisted: ReadonlySet<string> = new Set(),
): Map<string, { weight: number; reps: number | null }> {
  const best = new Map<string, { weight: number; reps: number | null }>()
  for (const s of sets) {
    if (s.is_warmup || s.weight_kg === null || s.reps === null) continue
    const cur = best.get(s.exercise_id)
    const better = assisted.has(s.exercise_id) ? s.weight_kg < (cur?.weight ?? Infinity) : s.weight_kg > (cur?.weight ?? -Infinity)
    if (!cur || better || (s.weight_kg === cur.weight && s.reps > (cur.reps ?? 0))) {
      best.set(s.exercise_id, { weight: s.weight_kg, reps: s.reps })
    }
  }
  return best
}

// Records of this workout: better than the best earlier working set of the same
// exercise (heavier; for assisted exercises, less assistance). An exercise with
// no earlier sessions is not a record, it is a first.
export function findRecords(
  sets: WorkoutSet[],
  priorBest: Record<string, number | null>,
  assisted: ReadonlySet<string> = new Set(),
): RecordHit[] {
  const hits: RecordHit[] = []
  for (const [exerciseId, best] of bestSets(sets, assisted)) {
    const prior = priorBest[exerciseId]
    if (prior === null || prior === undefined) continue
    const improved = assisted.has(exerciseId) ? best.weight < prior : best.weight > prior
    if (improved) hits.push({ exerciseId, weight: best.weight, reps: best.reps, previous: prior })
  }
  return hits
}

// Program that has waited longest since its last completed workout; programs
// that were never done come first (in list order).
export function nextProgram(programs: Program[], workouts: Workout[]): Program | null {
  if (programs.length === 0) return null
  const last = new Map<string, number>()
  for (const w of workouts) {
    if (!w.program_id || !w.completed_at) continue
    const at = parseUtc(w.completed_at).getTime()
    if (at > (last.get(w.program_id) ?? -Infinity)) last.set(w.program_id, at)
  }
  let pick = programs[0]
  let pickAt = last.get(pick.id) ?? -Infinity
  for (const p of programs.slice(1)) {
    const at = last.get(p.id) ?? -Infinity
    if (at < pickAt) {
      pick = p
      pickAt = at
    }
  }
  return pick
}

export function lastDoneAt(programId: string, workouts: Workout[]): Date | null {
  let best: number | null = null
  for (const w of workouts) {
    if (w.program_id !== programId || !w.completed_at) continue
    const at = parseUtc(w.completed_at).getTime()
    if (best === null || at > best) best = at
  }
  return best === null ? null : new Date(best)
}

export function startOfWeek(now: Date): Date {
  const d = new Date(now.getFullYear(), now.getMonth(), now.getDate())
  d.setDate(d.getDate() - ((d.getDay() + 6) % 7))
  return d
}

export function workoutsThisWeek(workouts: Workout[], now: Date): number {
  const from = startOfWeek(now).getTime()
  return workouts.filter((w) => w.completed_at && parseUtc(w.completed_at).getTime() >= from).length
}

export function daysSinceLast(workouts: Workout[], now: Date): number | null {
  let latest: number | null = null
  for (const w of workouts) {
    if (!w.completed_at) continue
    const at = parseUtc(w.completed_at).getTime()
    if (latest === null || at > latest) latest = at
  }
  if (latest === null) return null
  return Math.max(0, Math.floor((now.getTime() - latest) / 86_400_000))
}

// Volume of the last 4 weeks against the 4 weeks before them.
export function volumeChange4w(workouts: Workout[], now: Date): number | null {
  const DAY = 86_400_000
  let recent = 0
  let before = 0
  for (const w of workouts) {
    if (!w.completed_at) continue
    const age = now.getTime() - parseUtc(w.completed_at).getTime()
    if (age < 0) continue
    if (age < 28 * DAY) recent += workingVolume(w.sets)
    else if (age < 56 * DAY) before += workingVolume(w.sets)
  }
  return percentChange(recent, before)
}

export interface ExerciseUse {
  exerciseId: string
  name: string
  nameRu: string | null
  sets: number
}

// Exercises ordered by number of working sets, most used first.
export function topExercises(workouts: Workout[], limit: number): ExerciseUse[] {
  const acc = new Map<string, ExerciseUse>()
  for (const w of workouts) {
    for (const s of w.sets) {
      if (s.is_warmup) continue
      const cur = acc.get(s.exercise_id) ?? {
        exerciseId: s.exercise_id,
        name: s.exercise?.name ?? s.exercise_id,
        nameRu: s.exercise?.name_ru ?? null,
        sets: 0,
      }
      cur.sets += 1
      acc.set(s.exercise_id, cur)
    }
  }
  return [...acc.values()].sort((a, b) => b.sets - a.sets).slice(0, limit)
}
