import type { PreFillSet, ProgramSet, WorkoutSet } from '@/types'

export interface SetRowData {
  setNumber: number
  loggedSet: WorkoutSet | null
  templateSet: ProgramSet | null
  preFillSet: PreFillSet | null
  isWarmup: boolean
  isExtra: boolean
  showRpe: boolean
}

export function buildSetRows({
  exerciseId,
  templateSets,
  loggedSets,
  preFillSets,
  extraSetNumbers,
  skippedTemplateSets,
}: {
  exerciseId: string
  templateSets: ProgramSet[]
  loggedSets: WorkoutSet[]
  preFillSets: PreFillSet[]
  extraSetNumbers: number[]
  skippedTemplateSets: Set<string>
}): SetRowData[] {
  const rows: SetRowData[] = []

  for (const templateSet of templateSets) {
    const loggedSet = loggedSets.find(
      (set) => set.set_number === templateSet.set_number && set.exercise_id === exerciseId,
    )
    if (!loggedSet && skippedTemplateSets.has(`${exerciseId}:${templateSet.set_number}`)) {
      continue
    }
    const preFillSet = preFillSets.find((set) => set.set_number === templateSet.set_number)
    rows.push({
      setNumber: templateSet.set_number,
      loggedSet: loggedSet ?? null,
      templateSet,
      preFillSet: preFillSet ?? null,
      isWarmup: templateSet.is_warmup,
      isExtra: false,
      showRpe: false,
    })
  }

  const templateNumbers = new Set(templateSets.map((set) => set.set_number))
  const loggedExtras = loggedSets
    .filter((set) => !templateNumbers.has(set.set_number))
    .sort((a, b) => a.set_number - b.set_number)

  for (const extra of loggedExtras) {
    rows.push({
      setNumber: extra.set_number,
      loggedSet: extra,
      templateSet: null,
      preFillSet: null,
      isWarmup: extra.is_warmup,
      isExtra: true,
      showRpe: false,
    })
  }

  const existingNumbers = new Set(rows.map((row) => row.setNumber))
  for (const setNumber of extraSetNumbers) {
    if (!existingNumbers.has(setNumber)) {
      rows.push({
        setNumber,
        loggedSet: null,
        templateSet: null,
        preFillSet: null,
        isWarmup: false,
        isExtra: true,
        showRpe: false,
      })
    }
  }

  const workingSetNumbers = rows
    .filter((row) => !row.isWarmup)
    .map((row) => row.setNumber)
    .sort((a, b) => a - b)
  const afterFirstWorking = new Set(workingSetNumbers.slice(1))
  for (const row of rows) {
    row.showRpe = !row.isWarmup && afterFirstWorking.has(row.setNumber)
  }

  return rows
}

export type SetProgress = 'up' | 'same' | 'down' | null

// Compare a logged set with the same set last session via estimated 1RM
// (Epley), so heavier-but-fewer-reps is judged correctly. Assist machines
// invert the weight scale: less assist weight = more progress.
// null = not logged / warmup / no comparable history.
export function setProgress(row: SetRowData, isAssisted: boolean): SetProgress {
  if (row.isWarmup) return null
  const cur = row.loggedSet
  const pf = row.preFillSet
  if (!cur || !pf) return null
  if (cur.weight_kg == null || cur.reps == null || pf.weight_kg == null || pf.reps == null) return null
  if (cur.weight_kg === pf.weight_kg && cur.reps === pf.reps) return 'same'
  const e1rm = (w: number, r: number) => (isAssisted ? -w : w) * (1 + r / 30)
  const now = e1rm(cur.weight_kg, cur.reps)
  const prev = e1rm(pf.weight_kg, pf.reps)
  if (now > prev) return 'up'
  if (now < prev) return 'down'
  return 'same'
}

// The row to show by default: the first one that has not been logged yet.
export function firstOpenRow(rows: SetRowData[]): SetRowData | null {
  return rows.find((row) => !row.loggedSet) ?? null
}

// A block is complete when every row that was not skipped has been logged.
export function allRowsLogged(rows: SetRowData[]): boolean {
  return rows.every((row) => row.loggedSet !== null)
}

// Label shown in set tables: "W" for warmups, otherwise the working-set ordinal.
export function setLabels(rows: SetRowData[], warmupLabel: string): Map<number, string> {
  const labels = new Map<number, string>()
  let ordinal = 0
  for (const row of [...rows].sort((a, b) => a.setNumber - b.setNumber)) {
    labels.set(row.setNumber, row.isWarmup ? warmupLabel : String(++ordinal))
  }
  return labels
}
