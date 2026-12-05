<script setup lang="ts">
// Reserved spot at the bottom of the rest screen for the AI coach card.
// Renders nothing until something is slotted in.
</script>

<template>
  <div v-if="$slots.default" data-testid="coach-slot" class="w-full">
    <slot />
  </div>
</template>
