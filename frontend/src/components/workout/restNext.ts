// What comes after the rest: one set of one exercise, or a whole superset round.
export interface RestNext {
  // Exercise name for a single block; "Superset A" for a superset.
  title: string
  // "set 3" / "round 3"
  position: string
  // Single block: one item without a letter. Superset: A1, A2, ...
  items: Array<{ letter: string | null; name: string; value: string }>
}
