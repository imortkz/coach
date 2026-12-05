<script setup lang="ts">
import { onMounted, computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { useProgramsStore } from '@/stores/programs'

const { t } = useI18n()

const emit = defineEmits<{
  select: [programId: string]
}>()

const store = useProgramsStore()

onMounted(() => {
  store.fetchPrograms()
})

const programs = computed(() => store.programs)
const loading = computed(() => store.loading)

function totalSets(program: typeof programs.value[0]): number {
  return program.exercises.reduce((sum, ex) => sum + ex.sets.length, 0)
}
</script>

<template>
  <div>
    <h1 class="text-2xl font-bold text-tx mb-2">{{ t('workout.pick_title') }}</h1>
    <p class="text-mu text-sm mb-6">{{ t('workout.pick_subtitle') }}</p>

    <div v-if="loading" class="text-center py-12 text-mu">
      {{ t('workout.loading_programs') }}
    </div>

    <div v-else-if="programs.length === 0" class="text-center py-12">
      <p class="text-mu mb-4">{{ t('workout.no_programs') }}</p>
      <router-link
        to="/programs/new"
        class="text-acct hover:text-tx font-medium"
      >
        {{ t('workout.create_program_link') }}
      </router-link>
    </div>

    <div v-else class="space-y-3">
      <button
        v-for="program in programs"
        :key="program.id"
        class="w-full text-left border border-line rounded-lg p-4 hover:border-acc hover:bg-acc/10 transition-colors active:bg-acc/15"
        @click="emit('select', program.id)"
      >
        <h2 class="font-semibold text-tx">{{ program.name }}</h2>
        <p class="text-sm text-mu mt-1">
          {{ t('programs.exercise_count', program.exercises.length) }}
          <span class="mx-1">&middot;</span>
          {{ t('workout.set_count', totalSets(program)) }}
        </p>
      </button>
    </div>
  </div>
</template>
