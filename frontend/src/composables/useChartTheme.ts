import { computed } from 'vue'
import { Chart } from 'chart.js'
import { useThemeStore } from '@/stores/theme'

const NAMES = ['tx', 'mu', 'line', 's3', 'acct', 'ok', 'warn', 'danger', 'coach'] as const
export type ChartPalette = Record<(typeof NAMES)[number], string>

// Reads the design tokens from CSS so charts follow the active theme.
// Reactive: recomputes whenever the theme store re-applies the theme.
export function useChartTheme() {
  const theme = useThemeStore()
  const palette = computed<ChartPalette>(() => {
    void theme.revision
    const css = getComputedStyle(document.documentElement)
    const out = {} as ChartPalette
    for (const n of NAMES) out[n] = css.getPropertyValue(`--color-${n}`).trim()
    Chart.defaults.color = out.mu
    Chart.defaults.borderColor = out.line
    return out
  })
  return { palette }
}
