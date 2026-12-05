import { ref, computed, type Ref } from 'vue'
import { apiFetch } from '@/lib/apiFetch'
import { findRecords, percentChange, workingVolume, type RecordHit } from '@/lib/workoutStats'
import type { ExerciseHistoryResponse, Workout, WorkoutSet } from '@/types'

// Comparison data for the finish summary, read from existing endpoints only:
// the previous completed workout of the same program and each exercise's history.
// The workout being finished is not completed yet, so neither response contains it.
export function useWorkoutSummary(workout: Ref<Workout>) {
  const previousVolume = ref<number | null>(null)
  const priorBest = ref<Record<string, number | null>>({})
  const loading = ref(true)
  // Assisted machines: less weight means less help, so the best set is the lowest.
  const assisted = computed(
    () => new Set(workout.value.sets.filter((s) => s.exercise?.is_assisted).map((s) => s.exercise_id)),
  )

  async function loadPrevious(): Promise<void> {
    const programId = workout.value.program_id
    if (!programId) return
    const res = await apiFetch(`/api/workouts?limit=1&program_id=${encodeURIComponent(programId)}`)
    if (!res.ok) return
    const data: { items: Workout[] } = await res.json()
    const prev = data.items[0]
    previousVolume.value = prev ? workingVolume(prev.sets) : null
  }

  async function loadBest(exerciseId: string): Promise<[string, number | null]> {
    const res = await apiFetch(`/api/exercises/${exerciseId}/history?limit=50`)
    if (!res.ok) return [exerciseId, null]
    const data: ExerciseHistoryResponse = await res.json()
    const weights = data.sessions.flatMap((s) =>
      s.sets.filter((x) => !x.is_warmup && x.weight_kg !== null && x.reps !== null).map((x) => x.weight_kg as number),
    )
    if (!weights.length) return [exerciseId, null]
    return [exerciseId, assisted.value.has(exerciseId) ? Math.min(...weights) : Math.max(...weights)]
  }

  async function load(): Promise<void> {
    loading.value = true
    try {
      const ids = [...new Set(workout.value.sets.filter((s) => !s.is_warmup).map((s) => s.exercise_id))]
      const [, ...best] = await Promise.all([loadPrevious(), ...ids.map(loadBest)])
      priorBest.value = Object.fromEntries(best)
    } catch {
      // Comparison is optional: the summary still shows its own numbers.
    } finally {
      loading.value = false
    }
  }

  const volume = computed(() => workingVolume(workout.value.sets))
  const setCount = computed(() => workout.value.sets.filter((s: WorkoutSet) => !s.is_warmup).length)
  const volumeDelta = computed(() => percentChange(volume.value, previousVolume.value))
  const records = computed<RecordHit[]>(() => findRecords(workout.value.sets, priorBest.value, assisted.value))

  return { loading, load, volume, setCount, volumeDelta, records }
}
