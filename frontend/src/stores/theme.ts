import { defineStore } from 'pinia'
import { computed, ref } from 'vue'

export type ThemeMode = 'auto' | 'light' | 'dark'

const STORAGE_KEY = 'theme'
const META_COLORS = { light: '#f4f5f7', dark: '#0b0d10' } as const

function isThemeMode(v: unknown): v is ThemeMode {
  return v === 'auto' || v === 'light' || v === 'dark'
}

function readStored(): ThemeMode {
  try {
    const v = localStorage.getItem(STORAGE_KEY)
    return isThemeMode(v) ? v : 'auto'
  } catch {
    return 'auto'
  }
}

export const useThemeStore = defineStore('theme', () => {
  const mode = ref<ThemeMode>(readStored())
  const systemDark = ref(false)
  // Bumped after every apply so consumers (charts) can re-read CSS variables.
  const revision = ref(0)

  const resolved = computed<'light' | 'dark'>(() =>
    mode.value === 'auto' ? (systemDark.value ? 'dark' : 'light') : mode.value,
  )

  function apply() {
    const root = document.documentElement
    root.classList.toggle('dark', resolved.value === 'dark')
    document
      .querySelector('meta[name="theme-color"]')
      ?.setAttribute('content', META_COLORS[resolved.value])
    revision.value++
  }

  function setMode(next: ThemeMode) {
    mode.value = next
    try {
      localStorage.setItem(STORAGE_KEY, next)
    } catch {
      // storage unavailable (private mode) — theme still applies for this session
    }
    apply()
  }

  // Call once before mounting: follows prefers-color-scheme while mode is auto.
  function init() {
    const mq = window.matchMedia('(prefers-color-scheme: dark)')
    systemDark.value = mq.matches
    mq.addEventListener('change', (e) => {
      systemDark.value = e.matches
      apply()
    })
    apply()
  }

  return { mode, resolved, revision, setMode, init }
})
