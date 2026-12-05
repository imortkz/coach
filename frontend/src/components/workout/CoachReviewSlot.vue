<script setup lang="ts">
// Reserved spot on the finish summary for the AI coach review.
// Renders nothing until something is slotted in.
</script>

<template>
  <div v-if="$slots.default" data-testid="coach-review-slot" class="w-full">
    <slot />
  </div>
</template>
