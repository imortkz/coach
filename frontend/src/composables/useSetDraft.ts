import { ref, watch, type Ref } from 'vue'
import type { SetRowData } from '@/composables/useSetRows'
import type { DraftOverride, SuggestionInfo } from '@/types'

export interface DraftSource {
  exerciseId: string
  row: SetRowData
  suggestion: SuggestionInfo | null
  showSuggestion: boolean
  // What the AI coach proposed for this set; beats every other source but a logged set.
  override?: DraftOverride | null
}

// Editable weight/reps/RPE for the set currently in focus. Initial values:
// logged > coach override > suggestion (if shown) > last session > program target > empty.
export function useSetDraft(source: Ref<DraftSource | null>) {
  const weight = ref<number | null>(null)
  const reps = ref<number | null>(null)
  const rpe = ref<number | null>(null)

  function load() {
    const src = source.value
    if (!src) {
      weight.value = null
      reps.value = null
      rpe.value = null
      return
    }
    const { row, suggestion, showSuggestion, override } = src
    if (row.loggedSet) {
      weight.value = row.loggedSet.weight_kg
      reps.value = row.loggedSet.reps
      rpe.value = row.loggedSet.rpe
      return
    }
    rpe.value = null
    weight.value = row.preFillSet?.weight_kg ?? row.templateSet?.target_weight_kg ?? null
    reps.value = row.preFillSet?.reps ?? row.templateSet?.target_reps ?? null
    if (showSuggestion && suggestion?.type === 'weight' && suggestion.suggested_weight_kg !== null) {
      weight.value = suggestion.suggested_weight_kg
    }
    if (showSuggestion && suggestion?.type === 'reps' && suggestion.suggested_reps !== null) {
      reps.value = suggestion.suggested_reps
    }
    if (override?.weight_kg != null) weight.value = override.weight_kg
    if (override?.reps != null) reps.value = override.reps
  }

  watch(
    () => {
      const src = source.value
      return src
        ? [src.exerciseId, src.row.setNumber, src.row.loggedSet?.id ?? '', src.row.loggedSet?.rpe ?? '',
          src.showSuggestion, src.suggestion?.type ?? '',
          src.override?.weight_kg ?? '', src.override?.reps ?? ''].join('|')
        : ''
    },
    load,
    { immediate: true },
  )

  return { weight, reps, rpe, reset: load }
}

type Translate = (key: string, named?: Record<string, unknown>) => string

// Explicit progression recommendation: the target as words, not just a silent
// prefill. Only for the suggestion row, and only when it is a real bump.
export function recommendationFor(
  src: DraftSource | null,
  isAssisted: boolean,
  t: Translate,
): string | null {
  if (!src || src.row.loggedSet || !src.showSuggestion || !src.suggestion) return null
  const s = src.suggestion
  if (s.type === 'weight' && s.suggested_weight_kg != null) {
    const sign = isAssisted ? '-' : '+'
    const inc = s.increment != null ? ` (${sign}${s.increment})` : ''
    return t('workout.rec_weight', { weight: s.suggested_weight_kg, inc })
  }
  if (s.type === 'reps' && s.suggested_reps != null) {
    return t('workout.rec_reps', { reps: s.suggested_reps })
  }
  return null
}

// "65×12 · 75×12" — what the previous session looked like, working sets only.
export function lastTimeSummary(sets: Array<{ weight_kg: number | null; reps: number | null; is_warmup: boolean }>): string {
  return sets
    .filter((set) => !set.is_warmup && (set.weight_kg != null || set.reps != null))
    .map((set) => `${set.weight_kg ?? '—'}×${set.reps ?? '—'}`)
    .join(' · ')
}
