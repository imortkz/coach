<script setup lang="ts">
import { ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { useDisplayName } from '@/composables/useDisplayName'
import type { ProgramExercise } from '@/types'

export interface DrawerBlock {
  key: string
  letter: string | null
  members: ProgramExercise[]
  status: 'done' | 'current' | 'todo'
  doneSets: number
  totalSets: number
  summaries: string[]
}

defineProps<{
  open: boolean
  title: string
  blocks: DrawerBlock[]
  doneSets: number
  totalSets: number
}>()

const emit = defineEmits<{
  close: []
  select: [index: number]
  remove: [index: number]
  addSet: [exerciseId: string]
}>()

const { t } = useI18n()
const { displayName } = useDisplayName()
const confirmKey = ref<string | null>(null)

function memberLabel(block: DrawerBlock, i: number): string {
  return block.letter ? `${block.letter}${i + 1}` : ''
}
</script>

<template>
  <Transition name="drawer">
    <div v-if="open" data-testid="exercise-drawer" class="fixed inset-0 z-[60]">
      <div class="absolute inset-0 bg-black/60" @click="emit('close')" />
      <div class="absolute bottom-0 inset-x-0 mx-auto max-w-md max-h-[85vh] flex flex-col pb-[env(safe-area-inset-bottom)] bg-s1 rounded-t-[28px] border-t border-line">
        <div class="w-10 h-1 rounded-full bg-s3 mx-auto mt-2.5" />
        <div class="px-5 mt-3 flex justify-between items-center gap-3">
          <div class="text-lg font-bold text-tx truncate">{{ title }}</div>
          <div class="text-xs text-mu shrink-0 tabular-nums">
            {{ t('workout.drawer_progress', { done: doneSets, total: totalSets }) }}
          </div>
        </div>

        <div class="px-4 mt-3 pb-6 space-y-2 text-sm overflow-y-auto">
          <div
            v-for="(block, index) in blocks"
            :key="block.key"
            :data-testid="`drawer-block-${index}`"
            class="rounded-2xl px-3 py-3"
            :class="block.status === 'current' ? 'bg-acc/10 border border-acc/50' : block.status === 'done' ? 'bg-s2/60' : 'border border-line'"
          >
            <div class="flex items-center gap-3">
              <button
                type="button"
                data-testid="drawer-select"
                class="flex-1 min-w-0 flex items-center gap-3 text-left min-h-[44px]"
                @click="emit('select', index)"
              >
                <span
                  class="w-7 h-7 shrink-0 rounded-full flex items-center justify-center text-xs font-bold"
                  :class="block.status === 'done' ? 'bg-ok/20 text-ok' : block.status === 'current' ? 'bg-acc text-black' : 'bg-s3 text-mu'"
                >
                  {{ block.status === 'done' ? '✓' : block.status === 'current' ? `${block.doneSets}/${block.totalSets}` : index + 1 }}
                </span>
                <span class="flex-1 min-w-0">
                  <span v-if="block.letter" class="block text-[10px] font-bold uppercase tracking-wide text-acct">
                    {{ t('workout.superset_tag', { letter: block.letter }) }}
                  </span>
                  <span
                    v-for="(member, i) in block.members"
                    :key="member.exercise_id"
                    class="block"
                  >
                    <span class="block font-medium text-tx truncate" :class="block.status === 'current' && 'font-semibold'">
                      <template v-if="block.letter">{{ memberLabel(block, i) }} · </template>{{ displayName(member.exercise!) }}
                    </span>
                    <span class="block text-[11px] text-mu truncate tabular-nums">{{ block.summaries[i] }}</span>
                  </span>
                </span>
              </button>
              <button
                type="button"
                data-testid="drawer-remove"
                class="w-11 h-11 shrink-0 flex items-center justify-center rounded-xl text-danger hover:bg-danger/10"
                :title="block.letter ? t('workout.drawer_remove_superset') : t('workout.drawer_remove')"
                :aria-label="block.letter ? t('workout.drawer_remove_superset') : t('workout.drawer_remove')"
                @click="confirmKey = block.key"
              >
                <svg class="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16" />
                </svg>
              </button>
            </div>

            <div class="mt-1 flex flex-wrap gap-x-2">
              <button
                v-for="(member, i) in block.members"
                :key="member.exercise_id"
                type="button"
                :data-testid="`drawer-add-set-${member.exercise_id}`"
                class="h-11 px-2 text-xs font-medium text-acct rounded-xl hover:bg-acc/10"
                @click="emit('addSet', member.exercise_id)"
              >
                {{ t('workout.add_set') }}<template v-if="block.letter"> · {{ memberLabel(block, i) }}</template>
              </button>
            </div>

            <div
              v-if="confirmKey === block.key"
              data-testid="drawer-confirm"
              class="mt-1 p-3 rounded-xl bg-danger/10 border border-danger/30 flex items-center justify-between gap-2"
            >
              <p class="text-sm text-danger">{{ t('workout.remove_confirm') }}</p>
              <div class="flex items-center gap-2 shrink-0">
                <button
                  type="button"
                  data-testid="drawer-confirm-yes"
                  class="h-11 px-3 text-xs font-medium text-bg bg-danger rounded-lg"
                  @click="confirmKey = null; emit('remove', index)"
                >
                  {{ t('workout.remove_confirm_yes') }}
                </button>
                <button
                  type="button"
                  class="h-11 px-3 text-xs font-medium text-mu bg-s1 border border-line rounded-lg"
                  @click="confirmKey = null"
                >
                  {{ t('workout.remove_confirm_no') }}
                </button>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  </Transition>
</template>

<style scoped>
.drawer-enter-active,
.drawer-leave-active {
  transition: opacity 0.2s ease;
}
.drawer-enter-from,
.drawer-leave-to {
  opacity: 0;
}
</style>
