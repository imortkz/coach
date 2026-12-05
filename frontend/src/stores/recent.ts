import { apiFetch } from '@/lib/apiFetch'
import { ref } from 'vue'
import { defineStore } from 'pinia'
import type { Workout } from '@/types'

// Latest completed workouts (up to the API cap of 100, ~8+ weeks for this app) —
// the data behind the Today screen: next program in the cycle and the metrics.
export const useRecentWorkoutsStore = defineStore('recent', () => {
  const workouts = ref<Workout[]>([])
  const loading = ref(false)
  const loaded = ref(false)

  async function load() {
    loading.value = true
    try {
      const res = await apiFetch('/api/workouts?limit=100')
      if (!res.ok) throw new Error(res.statusText)
      const data: { items: Workout[] } = await res.json()
      workouts.value = data.items
    } catch (e) {
      console.error('Failed to load recent workouts:', e)
      workouts.value = []
    } finally {
      loading.value = false
      loaded.value = true
    }
  }

  return { workouts, loading, loaded, load }
})
