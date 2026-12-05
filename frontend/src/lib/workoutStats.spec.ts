import { describe, expect, it } from 'vitest'
import {
  daysSinceLast, findRecords, nextProgram, percentChange, topExercises,
  volumeChange4w, workingVolume, workoutsThisWeek,
} from '@/lib/workoutStats'
import type { Program, Workout, WorkoutSet } from '@/types'

function set(exercise_id: string, weight_kg: number | null, reps: number | null, is_warmup = false): WorkoutSet {
  return {
    id: Math.random().toString(), workout_id: 'w', exercise_id, set_number: 1, weight_kg, reps,
    is_warmup, logged_at: '2026-12-01T10:00:00Z', rpe: null, rest_seconds: null,
    exercise: { id: exercise_id, name: exercise_id.toUpperCase(), name_ru: null } as never,
  }
}

function workout(program_id: string | null, completed_at: string | null, sets: WorkoutSet[] = []): Workout {
  return { id: `${program_id}-${completed_at}`, program_id, program_version: 1, started_at: '2026-01-01T00:00:00Z', completed_at, sets }
}

function program(id: string): Program {
  return { id, name: id, created_at: '', rest_timer_disabled: false, exercises: [] }
}

describe('workingVolume', () => {
  it('sums weight × reps of working sets, ignoring warm-ups and sets without weight or reps', () => {
    const sets = [set('a', 100, 5), set('a', 60, 10, true), set('b', null, 10), set('b', 20, null), set('c', 10.5, 10)]
    expect(workingVolume(sets)).toBe(500 + 105)
  })
})

describe('percentChange', () => {
  it('rounds to whole percents and has no value without a base', () => {
    expect(percentChange(10400, 10000)).toBe(4)
    expect(percentChange(9000, 10000)).toBe(-10)
    expect(percentChange(100, null)).toBeNull()
    expect(percentChange(100, 0)).toBeNull()
  })
})

describe('findRecords', () => {
  it('flags only exercises that beat the earlier best, using the heaviest working set', () => {
    const sets = [set('bench', 60, 12, true), set('bench', 77.5, 10), set('bench', 75, 12), set('row', 50, 10), set('squat', 100, 5)]
    const hits = findRecords(sets, { bench: 75, row: 50, squat: null })
    expect(hits).toEqual([{ exerciseId: 'bench', weight: 77.5, reps: 10, previous: 75 }])
  })

  it('ignores exercises with no history and warm-up-only exercises', () => {
    expect(findRecords([set('a', 40, 10, true), set('b', 80, 5)], { a: 20, b: null })).toEqual([])
  })

  it('prefers more reps at the same top weight', () => {
    const hits = findRecords([set('a', 80, 5), set('a', 80, 8)], { a: 70 })
    expect(hits[0].reps).toBe(8)
  })
})

describe('nextProgram', () => {
  const programs = [program('d1'), program('d2'), program('d3')]

  it('picks the program that has waited longest', () => {
    const ws = [
      workout('d1', '2026-12-04T10:00:00Z'), workout('d2', '2026-11-20T10:00:00Z'),
      workout('d3', '2026-11-25T10:00:00Z'), workout('d2', '2026-11-10T10:00:00Z'),
    ]
    expect(nextProgram(programs, ws)?.id).toBe('d2')
  })

  it('prefers a program that was never done, first in list order', () => {
    const ws = [workout('d1', '2026-12-04T10:00:00Z')]
    expect(nextProgram(programs, ws)?.id).toBe('d2')
  })

  it('falls back to the first program without history and to null without programs', () => {
    expect(nextProgram(programs, [])?.id).toBe('d1')
    expect(nextProgram([], [])).toBeNull()
  })

  it('ignores unfinished workouts', () => {
    expect(nextProgram(programs, [workout('d1', null), workout('d2', '2026-12-01T00:00:00Z'), workout('d3', '2026-12-02T00:00:00Z')])?.id).toBe('d1')
  })
})

describe('Today metrics', () => {
  const now = new Date(2026, 11, 5, 12, 0, 0) // Saturday, local time
  const iso = (d: Date) => d.toISOString()

  it('counts this week from Monday and days since the last workout', () => {
    const ws = [
      workout('d1', iso(new Date(2026, 11, 2, 18))), // Wed
      workout('d1', iso(new Date(2026, 11, 3, 18))), // Thu
      workout('d1', iso(new Date(2026, 10, 27, 18))), // previous week
    ]
    expect(workoutsThisWeek(ws, now)).toBe(2)
    expect(daysSinceLast(ws, now)).toBe(1)
    expect(daysSinceLast([], now)).toBeNull()
  })

  it('compares the last 28 days with the 28 before', () => {
    const ws = [
      workout('d1', iso(new Date(2026, 11, 1)), [set('a', 100, 11)]), // 1100 recent
      workout('d1', iso(new Date(2026, 10, 1)), [set('a', 100, 10)]), // 1000 before
      workout('d1', iso(new Date(2026, 8, 1)), [set('a', 100, 50)]), // too old
    ]
    expect(volumeChange4w(ws, now)).toBe(10)
    expect(volumeChange4w([ws[0]], now)).toBeNull()
  })
})

describe('topExercises', () => {
  it('orders by working set count and skips warm-ups', () => {
    const ws = [workout('d1', '2026-12-01T00:00:00Z', [set('a', 1, 1), set('b', 1, 1), set('b', 1, 1), set('c', 1, 1, true)]), workout('d1', '2026-12-02T00:00:00Z', [set('b', 1, 1), set('a', 1, 1)])]
    expect(topExercises(ws, 2).map((e) => [e.exerciseId, e.sets])).toEqual([['b', 3], ['a', 2]])
  })

  it('treats a lower weight as the record for assisted exercises', () => {
    const mk = (w: number, r = 8) =>
      ({ id: String(w), workout_id: 'w', exercise_id: 'gr', set_number: 1, weight_kg: w, reps: r, is_warmup: false, logged_at: '', rpe: null, rest_seconds: null }) as WorkoutSet
    const assisted = new Set(['gr'])
    expect(findRecords([mk(30), mk(25)], { gr: 27.5 }, assisted)).toEqual([{ exerciseId: 'gr', weight: 25, reps: 8, previous: 27.5 }])
    expect(findRecords([mk(30), mk(35)], { gr: 27.5 }, assisted)).toEqual([])
    expect(findRecords([mk(35)], { gr: 27.5 })).toHaveLength(1)
  })
})
