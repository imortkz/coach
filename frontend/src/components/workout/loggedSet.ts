// What the coach needs to know about the set that has just been logged.
export interface LoggedSet {
  setId: string
  exerciseId: string
  supersetGroup: string | null
}
