<script setup lang="ts">
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import SetStepper from './SetStepper.vue'

const { t } = useI18n()

const RPE_VALUES = [6, 7, 8, 9, 10]

const props = defineProps<{
  showRpe: boolean
  recommendation: string | null
  targetReps: number | null
  secondary: 'delete' | 'skip' | 'remove' | null
}>()

const weight = defineModel<number | null>('weight', { required: true })
const reps = defineModel<number | null>('reps', { required: true })
const rpe = defineModel<number | null>('rpe', { required: true })

const emit = defineEmits<{ secondary: [] }>()

const secondaryLabel = computed(() => {
  if (props.secondary === 'delete') return t('workout.delete_set')
  return props.secondary === 'skip' ? t('workout.skip_set') : t('workout.remove_set')
})
</script>

<template>
  <div>
    <p
      v-if="recommendation"
      data-testid="recommendation"
      class="mb-2 px-1 text-xs font-medium text-ok"
    >
      {{ recommendation }}
    </p>

    <div class="grid grid-cols-2 gap-3">
      <SetStepper
        v-model="weight"
        testid="weight"
        decimal
        :step="2.5"
        :label="t('workout.weight_kg_label')"
        :hint="t('workout.step_hint', { step: 2.5 })"
      />
      <SetStepper
        v-model="reps"
        testid="reps"
        :step="1"
        :label="t('workout.reps_label')"
        :hint="targetReps !== null ? t('workout.target_hint', { n: targetReps }) : ''"
      />
    </div>

    <div v-if="showRpe" data-testid="rpe-picker" class="mt-2">
      <div class="mb-1.5 flex items-center justify-between gap-2">
        <span class="text-[11px] text-mu">{{ t('workout.rpe_question') }}</span>
        <button
          v-if="secondary"
          type="button"
          data-testid="set-secondary"
          class="h-8 px-2 -mr-2 text-xs font-medium text-danger rounded-lg"
          @click="emit('secondary')"
        >
          {{ secondaryLabel }}
        </button>
      </div>
      <div class="grid grid-cols-5 gap-1.5 text-sm">
        <button
          v-for="n in RPE_VALUES"
          :key="n"
          type="button"
          :data-testid="`rpe-${n}`"
          :aria-pressed="rpe === n"
          class="h-10 rounded-xl text-center transition-colors"
          :class="rpe === n ? 'bg-acc text-black font-bold' : 'bg-s2 text-tx'"
          @click="rpe = rpe === n ? null : n"
        >
          {{ n }}
        </button>
      </div>
    </div>

    <button
      v-else-if="secondary"
      type="button"
      data-testid="set-secondary"
      class="mt-2 h-11 w-full text-xs font-medium text-danger rounded-xl hover:bg-danger/10 transition-colors"
      @click="emit('secondary')"
    >
      {{ secondaryLabel }}
    </button>
  </div>
</template>
