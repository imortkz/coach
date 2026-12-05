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
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { useSettingsStore, type Language } from '@/stores/settings'
import { useThemeStore, type ThemeMode } from '@/stores/theme'

const { t } = useI18n()
const settings = useSettingsStore()
const theme = useThemeStore()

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
