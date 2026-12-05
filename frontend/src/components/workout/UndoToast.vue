<script setup lang="ts">
withDefaults(defineProps<{
  message: string
  visible: boolean
  // Placement; the workout screen moves it clear of its bottom action bar.
  offsetClass?: string
}>(), {
  offsetClass: 'bottom-20 sm:bottom-4',
})

const emit = defineEmits<{
  undo: []
}>()
</script>

<template>
  <Transition name="slide-up-toast">
    <div
      v-if="visible"
      class="fixed left-0 right-0 z-50 flex justify-center"
      :class="offsetClass"
    >
      <div class="mx-4 bg-tx text-bg rounded-lg shadow-lg px-4 py-3 flex items-center gap-3 max-w-md">
        <span class="text-sm flex-1">{{ message }}</span>
        <button
          class="text-sm font-bold text-bg underline hover:opacity-80 transition-colors uppercase tracking-wide"
          @click="emit('undo')"
        >
          Undo
        </button>
      </div>
    </div>
  </Transition>
</template>

<style scoped>
.slide-up-toast-enter-active,
.slide-up-toast-leave-active {
  transition: transform 0.3s ease, opacity 0.3s ease;
}
.slide-up-toast-enter-from,
.slide-up-toast-leave-to {
  transform: translateY(100%);
  opacity: 0;
}
</style>
