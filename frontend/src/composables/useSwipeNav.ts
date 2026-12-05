import { onMounted, onBeforeUnmount, type Ref } from 'vue'

// Horizontal swipe between blocks. Touches that start on an input or inside a
// [data-no-swipe] region (scrollable grids) are left alone.
export function useSwipeNav(
  elRef: Ref<HTMLElement | null>,
  onLeft: () => void,
  onRight: () => void,
  threshold: number = 70,
) {
  let startX = 0
  let startY = 0
  let ignore = false

  function handleTouchStart(e: TouchEvent) {
    const touch = e.touches[0]
    startX = touch.clientX
    startY = touch.clientY
    ignore = e.target instanceof Element && e.target.closest('input, [data-no-swipe]') !== null
  }

  function handleTouchEnd(e: TouchEvent) {
    if (ignore) return
    const touch = e.changedTouches[0]
    const dx = touch.clientX - startX
    const dy = Math.abs(touch.clientY - startY)
    if (Math.abs(dx) < threshold || Math.abs(dx) < dy * 1.5) return
    if (dx < 0) onLeft()
    else onRight()
  }

  onMounted(() => {
    elRef.value?.addEventListener('touchstart', handleTouchStart, { passive: true })
    elRef.value?.addEventListener('touchend', handleTouchEnd, { passive: true })
  })

  onBeforeUnmount(() => {
    elRef.value?.removeEventListener('touchstart', handleTouchStart)
    elRef.value?.removeEventListener('touchend', handleTouchEnd)
  })
}
