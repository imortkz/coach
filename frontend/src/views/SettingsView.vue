<template>
  <div class="max-w-lg mx-auto px-4 py-8">
    <h1 class="text-2xl font-bold mb-8 text-tx">
      {{ t('settings.title') }}
    </h1>

    <div class="bg-s1 rounded-2xl shadow-sm border border-line p-6 space-y-6">
      <div>
        <label class="block text-sm font-medium text-mu mb-3">
          {{ t('settings.theme_label') }}
        </label>
        <div class="flex gap-1 bg-s2 rounded-xl p-1" role="radiogroup">
          <button
            v-for="m in THEME_MODES"
            :key="m"
            type="button"
            role="radio"
            :aria-checked="theme.mode === m"
            @click="theme.setMode(m)"
            :class="[
              'flex-1 py-1.5 px-3 rounded-lg text-sm font-medium transition-colors',
              theme.mode === m ? 'bg-s1 text-tx shadow-sm' : 'text-mu hover:text-tx'
            ]"
          >
            {{ t('settings.theme_' + m) }}
          </button>
        </div>
      </div>

      <div>
        <label class="block text-sm font-medium text-mu mb-3">
          {{ t('settings.language_label') }}
        </label>

        <div class="flex gap-3">
          <button
            v-for="lang in LANGUAGES"
            :key="lang"
            @click="selectLanguage(lang)"
            :class="[
              'flex-1 py-2 px-4 rounded-xl border-2 font-medium transition-colors',
              settings.language === lang
                ? 'border-acc bg-acc/15 text-tx'
                : 'border-line text-mu hover:border-mu'
            ]"
          >
            {{ t('settings.language_' + lang) }}
          </button>
        </div>

        <p
          v-if="savedVisible"
          class="mt-3 text-sm text-ok font-medium"
        >
          {{ t('settings.language_saved') }}
        </p>
      </div>

      <div data-testid="coach-settings">
        <label class="block text-sm font-medium text-mu mb-3">
          {{ t('coach.section_title') }}
        </label>
        <p v-if="coach.enabled === false" data-testid="coach-disabled" class="text-sm text-mu mb-2">
          {{ t('coach.disabled_server') }}
        </p>
        <div class="rounded-xl border border-line divide-y divide-line text-sm" :class="!coach.active && 'opacity-50'">
          <div v-for="row in COACH_TOGGLES" :key="row.key" class="px-4 py-3 flex items-center justify-between gap-3">
            <span class="text-tx">{{ t('coach.' + row.label) }}</span>
            <button
              type="button"
              role="switch"
              :data-testid="`coach-toggle-${row.key}`"
              :aria-checked="row.value()"
              :aria-label="t('coach.' + row.label)"
              :disabled="!coach.active"
              class="relative w-11 h-6 shrink-0 rounded-full transition-colors"
              :class="row.value() ? 'bg-acc' : 'bg-s3'"
              @click="row.set(!row.value())"
            >
              <span
                class="absolute top-0.5 left-0.5 w-5 h-5 rounded-full bg-white shadow transition-transform"
                :class="row.value() && 'translate-x-5'"
              />
            </button>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { useSettingsStore, type Language } from '@/stores/settings'
import { useThemeStore, type ThemeMode } from '@/stores/theme'
import { useCoachStore } from '@/stores/coach'

const { t } = useI18n()
const settings = useSettingsStore()
const theme = useThemeStore()
const coach = useCoachStore()
void coach.ensureStatus()

const COACH_TOGGLES = [
  { key: 'tips', label: 'setting_tips', value: () => coach.tipsOn, set: (v: boolean) => coach.setTipsOn(v) },
  { key: 'review', label: 'setting_review', value: () => coach.reviewOn, set: (v: boolean) => coach.setReviewOn(v) },
]

const THEME_MODES: ThemeMode[] = ['auto', 'light', 'dark']
const LANGUAGES: Language[] = ['en', 'ru']

const savedVisible = ref(false)
let savedTimer: ReturnType<typeof setTimeout> | null = null

async function selectLanguage(lang: Language) {
  if (settings.language === lang) return
  await settings.setLanguage(lang)
  savedVisible.value = true
  if (savedTimer) clearTimeout(savedTimer)
  savedTimer = setTimeout(() => {
    savedVisible.value = false
  }, 2000)
}
</script>
