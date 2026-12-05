<script setup lang="ts">
import { computed } from 'vue'
import { Line } from 'vue-chartjs'
import {
  Chart,
  CategoryScale,
  LinearScale,
  PointElement,
  LineElement,
  Title,
  Tooltip,
  Legend,
  Filler,
} from 'chart.js'
import type { ExerciseSession } from '@/types'
import { useChartTheme } from '@/composables/useChartTheme'

Chart.register(CategoryScale, LinearScale, PointElement, LineElement, Title, Tooltip, Legend, Filler)

const props = defineProps<{
  sessions: ExerciseSession[]
}>()

const { palette } = useChartTheme()

const chartData = computed(() => {
  // Display chronologically (oldest first)
  const sorted = [...props.sessions].reverse()

  return {
    labels: sorted.map((s) =>
      new Date(s.date).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
    ),
    datasets: [
      {
        label: 'Best Set Weight (kg)',
        data: sorted.map((s) => s.best_weight),
        borderColor: palette.value.acct,
        backgroundColor: `color-mix(in srgb, ${palette.value.acct} 10%, transparent)`,
        tension: 0.3,
        yAxisID: 'y',
        pointRadius: 4,
        pointHoverRadius: 6,
      },
      {
        label: 'Total Volume',
        data: sorted.map((s) => s.total_volume),
        borderColor: palette.value.ok,
        backgroundColor: `color-mix(in srgb, ${palette.value.ok} 10%, transparent)`,
        tension: 0.3,
        yAxisID: 'y1',
        pointRadius: 4,
        pointHoverRadius: 6,
      },
    ],
  }
})

const chartOptions = computed(() => ({
  responsive: true,
  maintainAspectRatio: true,
  interaction: {
    mode: 'index' as const,
    intersect: false,
  },
  scales: {
    y: {
      type: 'linear' as const,
      position: 'left' as const,
      title: {
        display: true,
        text: 'Weight (kg)',
        font: { size: 11 },
      },
      grid: {
        color: palette.value.line,
      },
    },
    y1: {
      type: 'linear' as const,
      position: 'right' as const,
      title: {
        display: true,
        text: 'Volume',
        font: { size: 11 },
      },
      grid: {
        drawOnChartArea: false,
      },
    },
  },
  plugins: {
    legend: {
      position: 'bottom' as const,
      labels: {
        usePointStyle: true,
        padding: 16,
        font: { size: 12 },
      },
    },
  },
}))
</script>

<template>
  <div class="bg-s1 rounded-lg border border-line p-4">
    <Line :data="chartData" :options="chartOptions" />
  </div>
</template>
