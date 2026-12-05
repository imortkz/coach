<script setup lang="ts">
import { onMounted, computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { useProgramsStore } from '@/stores/programs'
import SectionTabs from '@/components/SectionTabs.vue'

const { t } = useI18n()
const store = useProgramsStore()

onMounted(() => {
  store.fetchPrograms()
})

const programs = computed(() => store.programs)
const loading = computed(() => store.loading)
const error = computed(() => store.error)

function formatDate(dateStr: string) {
  return new Date(dateStr).toLocaleDateString()
}

async function handleDelete(id: string, name: string) {
  if (!confirm(t('programs.delete_confirm', { name }))) return
  try {
    await store.deleteProgram(id)
  } catch (e) {
    alert(e instanceof Error ? e.message : t('programs.failed_delete'))
  }
}
</script>

<template>
  <div>
    <SectionTabs section="programs" />
    <div class="flex items-center justify-between mb-6">
      <h1 class="text-2xl font-bold text-tx">{{ t('programs.title') }}</h1>
      <router-link
        to="/programs/new"
        class="px-4 py-2 bg-acc text-black text-sm font-medium rounded-lg hover:opacity-90 transition-colors"
      >
        {{ t('programs.new') }}
      </router-link>
    </div>

    <div v-if="error" class="mb-4 p-3 bg-danger/10 text-danger rounded-lg text-sm">
      {{ error }}
    </div>

    <div v-if="loading" class="text-center py-12 text-mu">
      {{ t('programs.loading_list') }}
    </div>

    <div v-else-if="programs.length === 0" class="text-center py-12">
      <p class="text-mu mb-4">{{ t('programs.empty') }}</p>
      <router-link
        to="/programs/new"
        class="text-acct hover:text-tx font-medium"
      >
        {{ t('programs.create_one') }}
      </router-link>
    </div>

    <div v-else class="space-y-3">
      <div
        v-for="program in programs"
        :key="program.id"
        class="border border-line rounded-lg p-4 hover:border-line transition-colors"
      >
        <div class="flex items-center justify-between">
          <div>
            <h2 class="font-semibold text-tx">{{ program.name }}</h2>
            <p class="text-sm text-mu mt-1">
              {{ t('programs.exercise_count', program.exercises.length) }}
              <span class="mx-1">&middot;</span>
              {{ t('programs.created_at', { date: formatDate(program.created_at) }) }}
            </p>
          </div>
          <div class="flex items-center gap-2">
            <router-link
              :to="`/programs/${program.id}/edit`"
              class="px-3 py-1.5 text-sm text-tx border border-line rounded-md hover:bg-s2 transition-colors"
            >
              {{ t('programs.edit_action') }}
            </router-link>
            <button
              @click="handleDelete(program.id, program.name)"
              class="px-3 py-1.5 text-sm text-danger border border-danger/30 rounded-md hover:bg-danger/10 transition-colors"
            >
              {{ t('programs.delete') }}
            </button>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
