import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { effectScope } from 'vue'
import { useRestTimer } from './useRestTimer'

describe('useRestTimer', () => {
  let scope: ReturnType<typeof effectScope>
  let timer: ReturnType<typeof useRestTimer>

  beforeEach(() => {
    vi.useFakeTimers()
    scope = effectScope()
    timer = scope.run(() => useRestTimer(120))!
  })
  afterEach(() => {
    scope.stop()
    vi.useRealTimers()
  })

  it('adds 30 seconds and grows the total when it would overflow the ring', () => {
    timer.start(60)
    timer.adjust(30)
    expect(timer.remaining.value).toBe(90)
    expect(timer.total.value).toBe(90)
  })

  it('keeps the total when the extra time still fits', () => {
    timer.start(120)
    vi.advanceTimersByTime(50_000)
    timer.adjust(30)
    expect(timer.remaining.value).toBe(100)
    expect(timer.total.value).toBe(120)
  })

  it('subtracts 15 seconds', () => {
    timer.start(60)
    timer.adjust(-15)
    expect(timer.remaining.value).toBe(45)
    expect(timer.isRunning.value).toBe(true)
  })

  it('never goes below zero: the rest ends instead', () => {
    timer.start(10)
    timer.adjust(-15)
    expect(timer.remaining.value).toBe(0)
    expect(timer.isRunning.value).toBe(false)
  })

  it('keeps counting down from the adjusted end time', () => {
    timer.start(60)
    timer.adjust(30)
    vi.advanceTimersByTime(10_000)
    expect(timer.remaining.value).toBe(80)
  })

  it('ignores adjust when no rest is running', () => {
    timer.adjust(30)
    expect(timer.remaining.value).toBe(0)
    expect(timer.isRunning.value).toBe(false)
  })
})
