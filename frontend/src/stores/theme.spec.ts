import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { useThemeStore } from './theme'

function mockSystemDark(initial: boolean) {
  let listener: ((e: { matches: boolean }) => void) | null = null
  vi.stubGlobal('matchMedia', () => ({
    matches: initial,
    addEventListener: (_: string, cb: (e: { matches: boolean }) => void) => {
      listener = cb
    },
  }))
  return (matches: boolean) => listener?.({ matches })
}

describe('theme store', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    localStorage.clear()
    document.documentElement.className = ''
    document.head.innerHTML = '<meta name="theme-color" content="#f4f5f7">'
  })

  it('follows the system theme in auto mode and reacts to changes', () => {
    const fire = mockSystemDark(true)
    const theme = useThemeStore()
    theme.init()
    expect(document.documentElement.classList.contains('dark')).toBe(true)
    fire(false)
    expect(document.documentElement.classList.contains('dark')).toBe(false)
  })

  it('persists an explicit choice and ignores the system theme', () => {
    mockSystemDark(true)
    const theme = useThemeStore()
    theme.init()
    theme.setMode('light')
    expect(localStorage.getItem('theme')).toBe('light')
    expect(document.documentElement.classList.contains('dark')).toBe(false)
    expect(document.querySelector('meta[name="theme-color"]')?.getAttribute('content')).toBe('#f4f5f7')
    theme.setMode('dark')
    expect(document.documentElement.classList.contains('dark')).toBe(true)
    expect(document.querySelector('meta[name="theme-color"]')?.getAttribute('content')).toBe('#0b0d10')
  })

  it('falls back to auto for an invalid stored value', () => {
    localStorage.setItem('theme', 'purple')
    mockSystemDark(false)
    expect(useThemeStore().mode).toBe('auto')
  })
})
