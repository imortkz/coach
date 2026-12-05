<script setup lang="ts">
// In-app confirmation as a bottom sheet (instead of window.confirm, which looks
// foreign in the PWA and cannot be themed).
defineProps<{
  open: boolean
  title: string
  message?: string
  confirmLabel: string
  cancelLabel: string
}>()

const emit = defineEmits<{
  confirm: []
  cancel: []
}>()
</script>

<template>
  <Transition name="sheet">
    <div v-if="open" data-testid="confirm-sheet" class="fixed inset-0 z-[70]" role="dialog" aria-modal="true">
      <div class="absolute inset-0 bg-black/50" data-testid="confirm-sheet-backdrop" @click="emit('cancel')" />
      <div
        class="sheet-panel absolute inset-x-0 bottom-0 mx-auto max-w-md bg-s1 border-t border-line rounded-t-[28px] px-5 pt-3 pb-[calc(1.25rem+env(safe-area-inset-bottom))]"
      >
        <div class="w-10 h-1 rounded-full bg-s3 mx-auto mb-4" />
        <p class="text-lg font-bold text-tx">{{ title }}</p>
        <p v-if="message" class="text-sm text-mu mt-1">{{ message }}</p>
        <div class="grid grid-cols-2 gap-3 mt-5">
          <button
            type="button"
            data-testid="confirm-sheet-cancel"
            class="h-12 rounded-2xl bg-s2 text-tx font-semibold"
            @click="emit('cancel')"
          >
            {{ cancelLabel }}
          </button>
          <button
            type="button"
            data-testid="confirm-sheet-confirm"
            class="h-12 rounded-2xl bg-danger text-white font-semibold"
            @click="emit('confirm')"
          >
            {{ confirmLabel }}
          </button>
        </div>
      </div>
    </div>
  </Transition>
</template>

<style scoped>
.sheet-enter-active,
.sheet-leave-active {
  transition: opacity 0.2s ease;
}
.sheet-enter-active .sheet-panel,
.sheet-leave-active .sheet-panel {
  transition: transform 0.25s ease;
}
.sheet-enter-from,
.sheet-leave-to {
  opacity: 0;
}
.sheet-enter-from .sheet-panel,
.sheet-leave-to .sheet-panel {
  transform: translateY(100%);
}
</style>
