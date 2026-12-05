<script setup lang="ts">
import { useI18n } from 'vue-i18n'

const { t } = useI18n()

const props = withDefaults(defineProps<{
  modelValue: number | null
  label: string
  hint?: string
  step: number
  testid: string
  decimal?: boolean
}>(), {
  hint: '',
  decimal: false,
})

const emit = defineEmits<{ 'update:modelValue': [value: number | null] }>()

// Round to 2 decimals so repeated 2.5 steps never drift (e.g. 7.500000001).
function bump(direction: -1 | 1) {
  const next = Math.round(((props.modelValue ?? 0) + direction * props.step) * 100) / 100
  emit('update:modelValue', Math.max(0, next))
}

function onInput(event: Event) {
  const value = parseFloat((event.target as HTMLInputElement).value)
  emit('update:modelValue', Number.isNaN(value) ? null : value)
}
</script>

<template>
  <div class="rounded-2xl bg-s2 p-2.5">
    <div class="text-[11px] text-mu text-center">{{ label }}<template v-if="hint"> · {{ hint }}</template></div>
    <input
      :data-testid="`${testid}-input`"
      type="number"
      :inputmode="decimal ? 'decimal' : 'numeric'"
      :value="modelValue ?? ''"
      placeholder="--"
      class="mt-0.5 min-w-0 w-full text-center text-4xl font-bold bg-transparent text-tx focus:outline-none"
      @input="onInput"
    />
    <div class="mt-1 grid grid-cols-2 gap-2">
      <button
        type="button"
        :data-testid="`${testid}-dec`"
        :aria-label="t('workout.decrease')"
        class="h-11 rounded-xl bg-s3 flex items-center justify-center text-xl text-tx active:opacity-70"
        @click="bump(-1)"
      >
        −
      </button>
      <button
        type="button"
        :data-testid="`${testid}-inc`"
        :aria-label="t('workout.increase')"
        class="h-11 rounded-xl bg-s3 flex items-center justify-center text-xl text-tx active:opacity-70"
        @click="bump(1)"
      >
        +
      </button>
    </div>
  </div>
</template>
