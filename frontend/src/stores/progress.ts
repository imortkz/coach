import { apiFetch } from '@/lib/apiFetch'
import { ref } from 'vue'
import { defineStore } from 'pinia'
import type { Workout } from '@/types'
import { parseUtc } from '@/lib/workoutStats'

const PAGE = 100
const MAX_PAGES = 6

// Completed workouts inside the selected period, used to pick the top exercises.
// The totals themselves (volume, frequency, records) come from the report endpoint.
export const useProgressStore = defineStore('progress', () => {
  const workouts = ref<Workout[]>([])
  const loading = ref(false)

  async function load(weeks: number, now: Date = new Date()) {
    loading.value = true
    const since = now.getTime() - weeks * 7 * 86_400_000
    const acc: Workout[] = []
    try {
      for (let page = 0; page < MAX_PAGES; page++) {
        const res = await apiFetch(`/api/workouts?limit=${PAGE}&offset=${page * PAGE}`)
        if (!res.ok) throw new Error(res.statusText)
        const data: { items: Workout[] } = await res.json()
        for (const w of data.items) {
          if (w.completed_at && parseUtc(w.completed_at).getTime() >= since) acc.push(w)
        }
        const oldest = data.items[data.items.length - 1]
        if (data.items.length < PAGE || !oldest?.completed_at || parseUtc(oldest.completed_at).getTime() < since) break
      }
      workouts.value = acc
    } catch (e) {
      console.error('Failed to load period workouts:', e)
      workouts.value = []
    } finally {
      loading.value = false
    }
  }

  return { workouts, loading, load }
})
