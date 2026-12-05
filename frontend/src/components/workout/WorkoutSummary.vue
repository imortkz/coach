<script setup lang="ts">
import { computed, onMounted, toRef } from 'vue'
import { useI18n } from 'vue-i18n'
import { useWorkoutSummary } from '@/composables/useWorkoutSummary'
import { parseUtc } from '@/lib/workoutStats'
import CoachReviewSlot from './CoachReviewSlot.vue'
import CoachReviewCard from './CoachReviewCard.vue'
import type { Workout } from '@/types'

const { t } = useI18n()

const props = defineProps<{
  workout: Workout
  programName: string
  exerciseNames: Record<string, string>
  saving?: boolean
  // The workout is already saved (the coach review is on its way): only "Close" is left.
  saved?: boolean
}>()

// Shown before the workout is completed: "Save" confirms, "Back" returns to the
// workout untouched. Nothing is written until confirm.
const emit = defineEmits<{
  confirm: []
  cancel: []
  close: []
}>()


const { load, volume, setCount, volumeDelta, records } = useWorkoutSummary(toRef(props, 'workout'))
onMounted(load)

const durationText = computed(() => {
  if (!props.workout.started_at) return '--'
  const totalMins = Math.max(0, Math.floor((Date.now() - parseUtc(props.workout.started_at).getTime()) / 60000))
  if (totalMins < 60) return `${totalMins} ${t('summary.min_short')}`
  return `${Math.floor(totalMins / 60)}${t('summary.hours_short')} ${totalMins % 60}${t('summary.mins_short')}`
})

const volumeDisplay = computed(() => {
  if (volume.value >= 1000) return `${(volume.value / 1000).toFixed(1)} ${t('summary.tons')}`
  return `${Math.round(volume.value)} ${t('summary.kg')}`
})

const deltaText = computed(() => {
  const d = volumeDelta.value
  if (d === null) return '—'
  return `${d > 0 ? '+' : ''}${d}%`
})
const deltaClass = computed(() => {
  const d = volumeDelta.value
  if (d === null || d === 0) return 'text-tx'
  return d > 0 ? 'text-ok' : 'text-warn'
})

function recordName(id: string): string {
  return props.exerciseNames[id] ?? id
}
</script>

<template>
  <div class="fixed inset-0 z-[60] bg-bg overflow-y-auto" data-testid="workout-summary">
    <div class="max-w-md mx-auto px-5 pt-6 pb-40">
      <p class="text-acct text-sm font-semibold">{{ saved ? '✓ ' + t('coach.saved') : t('summary.ready') }}</p>
      <h2 class="text-2xl font-bold text-tx mt-1">{{ programName }} · {{ durationText }}</h2>

      <div class="mt-4 grid grid-cols-3 gap-2">
        <div class="rounded-2xl bg-s1 border border-line p-3">
          <div class="text-xl font-bold text-tx" data-testid="summary-sets">{{ setCount }}</div>
          <div class="text-[11px] text-mu">{{ t('summary.sets_label', setCount) }}</div>
        </div>
        <div class="rounded-2xl bg-s1 border border-line p-3">
          <div class="text-xl font-bold text-tx" data-testid="summary-volume">{{ volumeDisplay }}</div>
          <div class="text-[11px] text-mu">{{ t('summary.volume') }}</div>
        </div>
        <div class="rounded-2xl bg-s1 border border-line p-3">
          <div class="text-xl font-bold" :class="deltaClass" data-testid="summary-delta">{{ deltaText }}</div>
          <div class="text-[11px] text-mu">{{ t('summary.vs_previous') }}</div>
        </div>
      </div>

      <div
        v-for="rec in records"
        :key="rec.exerciseId"
        data-testid="summary-record"
        class="mt-3 rounded-2xl bg-acc/10 border border-acc/40 px-4 py-3 flex items-center gap-3"
      >
        <span class="w-9 h-9 shrink-0 rounded-full bg-acc text-black flex items-center justify-center font-bold">★</span>
        <div class="text-sm text-tx">
          <b>{{ t('summary.record') }}:</b> {{ recordName(rec.exerciseId) }} {{ rec.weight }}{{ rec.reps !== null ? ` × ${rec.reps}` : '' }}
          <span class="text-mu">— {{ t('summary.was', { n: rec.previous }) }}</span>
        </div>
      </div>

      <CoachReviewSlot v-if="saved">
        <CoachReviewCard :workout-id="workout.id" />
      </CoachReviewSlot>
    </div>

    <div class="fixed bottom-0 inset-x-0 bg-bg/95 border-t border-line pb-[env(safe-area-inset-bottom)]">
      <div v-if="saved" class="max-w-md mx-auto px-5 py-3">
        <button
          type="button"
          data-testid="summary-close"
          class="w-full h-12 text-sm font-semibold text-tx bg-s2 rounded-2xl hover:bg-s3 transition-colors"
          @click="emit('close')"
        >
          {{ t('coach.close') }}
        </button>
      </div>
      <div v-else class="max-w-md mx-auto px-5 py-3 flex gap-3">
        <button
          type="button"
          data-testid="summary-cancel"
          class="flex-1 h-12 text-sm font-semibold text-tx bg-s2 rounded-2xl hover:bg-s3 transition-colors"
          :disabled="saving"
          @click="emit('cancel')"
        >
          {{ t('summary.keep_going') }}
        </button>
        <button
          type="button"
          data-testid="summary-confirm"
          class="flex-1 h-12 text-sm font-bold text-black bg-acc rounded-2xl hover:opacity-90 transition-opacity disabled:opacity-60"
          :disabled="saving"
          @click="emit('confirm')"
        >
          {{ saving ? t('workout.finishing') : t('summary.finish') }}
        </button>
      </div>
    </div>
  </div>
</template>
