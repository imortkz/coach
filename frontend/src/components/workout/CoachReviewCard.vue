<script setup lang="ts">
import { useI18n } from 'vue-i18n'
import { useCoachStore } from '@/stores/coach'
import type { CoachBullet, CoachFeel } from '@/types'

// The coach's post-workout review and the "how do you feel" answer. Lives in the
// summary's review slot once the workout has been saved.
const props = defineProps<{ workoutId: string }>()

const { t } = useI18n()
const coach = useCoachStore()

const FEELS: CoachFeel[] = ['drained', 'ok', 'more']
const MARKS: Record<CoachBullet['type'], { mark: string; cls: string }> = {
  good: { mark: '↑', cls: 'text-ok' },
  warn: { mark: '!', cls: 'text-warn' },
  next: { mark: '→', cls: 'text-coacht' },
}
</script>

<template>
  <div v-if="coach.reviewState === 'loading' || coach.reviewState === 'ready'" class="mt-3">
  <div v-if="coach.reviewState === 'loading'" data-testid="coach-review-loading" class="rounded-2xl bg-s1 border border-coach/40 p-4" aria-busy="true">
    <div class="flex items-center gap-2 text-coacht text-xs font-semibold">
      <span class="w-5 h-5 rounded-full bg-coach/20 flex items-center justify-center text-[10px]">AI</span>
      {{ t('coach.review_label') }}
    </div>
    <p class="sr-only">{{ t('coach.review_loading') }}</p>
    <div class="mt-3 space-y-2.5" aria-hidden="true">
      <div v-for="width in ['w-full', 'w-5/6', 'w-2/3']" :key="width" :class="['h-3.5 rounded bg-s3 animate-pulse', width]" />
    </div>
  </div>

  <template v-else-if="coach.reviewState === 'ready' && coach.review">
    <div data-testid="coach-review" class="rounded-2xl bg-s1 border border-coach/40 p-4">
      <div class="flex items-center gap-2 text-coacht text-xs font-semibold">
        <span class="w-5 h-5 rounded-full bg-coach/20 flex items-center justify-center text-[10px]">AI</span>
        {{ t('coach.review_label') }}
      </div>
      <div class="mt-3 space-y-2.5 text-[13.5px] leading-snug text-tx">
        <div v-for="(bullet, index) in coach.review.bullets" :key="index" data-testid="coach-bullet" :data-type="bullet.type" class="flex gap-2">
          <span :class="['font-bold w-3 shrink-0', MARKS[bullet.type].cls]">{{ MARKS[bullet.type].mark }}</span>
          <span>{{ bullet.text }}</span>
        </div>
      </div>
    </div>

    <div class="mt-3 rounded-2xl bg-s1 border border-line p-4">
      <div class="text-sm text-tx">{{ t('coach.feel_title') }}</div>
      <div class="grid grid-cols-3 gap-2 mt-2 text-sm" role="radiogroup" :aria-label="t('coach.feel_title')">
        <button
          v-for="feel in FEELS"
          :key="feel"
          type="button"
          role="radio"
          :data-testid="`coach-feel-${feel}`"
          :aria-checked="coach.review.feel === feel"
          :class="[
            'min-h-11 rounded-xl text-center transition-colors',
            coach.review.feel === feel ? 'bg-coach text-white dark:text-black font-semibold' : 'bg-s2 text-tx',
          ]"
          @click="coach.setFeel(props.workoutId, feel)"
        >
          {{ t('coach.feel_' + feel) }}
        </button>
      </div>
    </div>
  </template>
  </div>
</template>
