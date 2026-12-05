<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { useI18n } from 'vue-i18n'
import { Bar } from 'vue-chartjs'
import { Chart, CategoryScale, LinearScale, BarElement, Tooltip } from 'chart.js'
import { useHistoryStore } from '@/stores/history'
import { useProgramsStore } from '@/stores/programs'
import { useReportStore } from '@/stores/report'
import { useProgressStore } from '@/stores/progress'
import { useChartTheme } from '@/composables/useChartTheme'
import { percentChange, topExercises } from '@/lib/workoutStats'
import WorkoutCard from '@/components/history/WorkoutCard.vue'
import ProgramVersionModal from '@/components/history/ProgramVersionModal.vue'
import SectionTabs from '@/components/SectionTabs.vue'

Chart.register(CategoryScale, LinearScale, BarElement, Tooltip)

const { t, locale } = useI18n()
const historyStore = useHistoryStore()
const programsStore = useProgramsStore()
const reportStore = useReportStore()
const progressStore = useProgressStore()
const { palette } = useChartTheme()

// Report API accepts 1..52 weeks; "year" is the 52-week maximum.
const PERIODS = [
  { weeks: 4, label: 'progress.period_4' },
  { weeks: 12, label: 'progress.period_12' },
  { weeks: 52, label: 'progress.period_52' },
] as const

const weeks = ref<number>(12)

function loadPeriod(n: number) {
  weeks.value = n
  reportStore.load(n)
  progressStore.load(n)
}

// Weekly totals in tonnes (all muscle groups summed).
const weeklyTons = computed(() => {
  const r = reportStore.report
  if (!r) return []
  const sums = new Map<string, number>()
  for (const e of r.volume_by_week) sums.set(e.week, (sums.get(e.week) ?? 0) + e.volume_kg)
  const all = r.weeks.map((w) => ({ week: w, tons: (sums.get(w) ?? 0) / 1000 }))
  // Skip the empty weeks before the first workout so a year view is not mostly blank.
  const first = all.findIndex((w) => w.tons > 0)
  return first <= 0 ? all : all.slice(first)
})

const hasVolume = computed(() => weeklyTons.value.some((w) => w.tons > 0))

// Second half of the period against the first half.
const volumeTrend = computed(() => {
  const list = weeklyTons.value
  if (list.length < 2) return null
  const mid = Math.floor(list.length / 2)
  const first = list.slice(0, mid).reduce((a, w) => a + w.tons, 0)
  const second = list.slice(mid).reduce((a, w) => a + w.tons, 0)
  return percentChange(second, first)
})
const trendText = computed(() => {
  const d = volumeTrend.value
  return d === null ? '' : t('progress.volume_change', { pct: `${d > 0 ? '+' : ''}${d}%` })
})

const chartData = computed(() => {
  const list = weeklyTons.value
  return {
    labels: list.map((w) => w.week.replace(/^\d+-/, '')),
    datasets: [
      {
        data: list.map((w) => Math.round(w.tons * 10) / 10),
        backgroundColor: list.map((_, i) => (i === list.length - 1 ? palette.value.acct : palette.value.s3)),
        borderRadius: 4,
      },
    ],
  }
})

const chartOptions = computed(() => ({
  responsive: true,
  maintainAspectRatio: false,
  scales: {
    x: { grid: { display: false }, ticks: { autoSkip: true, maxTicksLimit: 8, font: { size: 10 } } },
    y: { beginAtZero: true, grid: { color: palette.value.line }, ticks: { font: { size: 10 } } },
  },
  plugins: { legend: { display: false }, tooltip: { intersect: false } },
}))

interface BestCard {
  id: string
  name: string
  best: number | null
  delta: number | null
}

// Three most-trained exercises of the period with their best weight; the delta is
// the improvement over the best before the period (same numbers as the report).
const bestCards = computed<BestCard[]>(() => {
  const prs = reportStore.report?.personal_records ?? []
  return topExercises(progressStore.workouts, 3).map((ex) => {
    const pr = prs.find((p) => p.exercise_name === ex.name)
    const name = locale.value === 'ru' && ex.nameRu ? ex.nameRu : ex.name
    const delta = pr && pr.previous_best !== null ? pr.best_weight_in_period - pr.previous_best : null
    return { id: ex.exerciseId, name, best: pr?.best_weight_in_period ?? null, delta }
  })
})

const frequencyPerWeek = computed(() => {
  const r = reportStore.report
  if (!r || r.weeks.length === 0) return null
  // Averaged from the first week with a workout, so a long period is not diluted by weeks before you started.
  const counts = r.frequency_by_week.map((e) => e.count)
  const first = counts.findIndex((c) => c > 0)
  if (first < 0) return '0.0'
  const active = counts.slice(first)
  return (active.reduce((a, c) => a + c, 0) / active.length).toFixed(1)
})

function formatNum(n: number): string {
  return String(Math.round(n * 100) / 100)
}

// Track expanded workout IDs
const expandedIds = ref<Set<string>>(new Set())

// Program-version snapshot modal (M010)
const viewingVersion = ref<{ programId: string; version: number } | null>(null)

function onViewVersion(programId: string, version: number) {
  viewingVersion.value = { programId, version }
}

// Initial load state (vs. load-more)
const initialLoading = ref(true)

// Program name lookup
const programNameMap = computed(() => {
  const map = new Map<string, string>()
  for (const p of programsStore.programs) {
    map.set(p.id, p.name)
  }
  return map
})

function getProgramName(programId: string | null): string {
  if (programId === null) return ''
  return programNameMap.value.get(programId) || t('history.unknown_program')
}

function toggleExpand(id: string) {
  if (expandedIds.value.has(id)) {
    expandedIds.value.delete(id)
  } else {
    expandedIds.value.add(id)
  }
}

async function onDeleteWorkout(id: string) {
  if (!confirm(t('history.delete_confirm'))) return
  try {
    await historyStore.deleteWorkout(id)
    expandedIds.value.delete(id)
  } catch (e) {
    alert(e instanceof Error ? e.message : t('history.failed_delete'))
  }
}

function onFilterChange(event: Event) {
  const value = (event.target as HTMLSelectElement).value
  const programId = value === '' ? null : value
  expandedIds.value.clear()
  historyStore.setFilter(programId)
}

async function loadMore() {
  await historyStore.loadWorkouts()
}

onMounted(async () => {
  loadPeriod(weeks.value)
  // Fetch programs for name lookup and filter dropdown
  if (programsStore.programs.length === 0) {
    await programsStore.fetchPrograms()
  }
  await historyStore.loadWorkouts(true)
  initialLoading.value = false
})
</script>

<template>
  <div class="max-w-md mx-auto">
    <SectionTabs section="progress" />
    <!-- Header + period -->
    <div class="flex items-end justify-between mb-4">
      <h1 class="text-2xl font-bold text-tx">{{ t('progress.title') }}</h1>
      <div class="flex bg-s1 border border-line rounded-xl p-0.5 text-xs" role="group">
        <button
          v-for="p in PERIODS"
          :key="p.weeks"
          type="button"
          data-testid="period-btn"
          class="px-2.5 py-1 rounded-lg transition-colors"
          :class="weeks === p.weeks ? 'bg-s3 text-tx font-semibold' : 'text-mu'"
          @click="loadPeriod(p.weeks)"
        >
          {{ t(p.label) }}
        </button>
      </div>
    </div>

    <!-- Volume by week -->
    <div class="rounded-2xl bg-s1 border border-line p-4">
      <div class="flex justify-between text-xs text-mu">
        <span>{{ t('progress.volume_title') }}</span>
        <span v-if="trendText" :class="(volumeTrend ?? 0) >= 0 ? 'text-ok' : 'text-warn'">{{ trendText }}</span>
      </div>
      <div v-if="reportStore.loading" class="h-28 mt-3 flex items-center justify-center">
        <div class="h-5 w-5 border-2 border-acc border-t-transparent rounded-full animate-spin"></div>
      </div>
      <div v-else-if="hasVolume" class="h-32 mt-3" data-testid="volume-chart">
        <Bar :data="chartData" :options="chartOptions" />
      </div>
      <p v-else class="text-mu text-sm py-8 text-center">{{ t('progress.no_data') }}</p>
    </div>

    <!-- Best weights + frequency -->
    <div v-if="reportStore.report" class="mt-3 grid grid-cols-2 gap-2" data-testid="progress-cards">
      <RouterLink
        v-for="card in bestCards"
        :key="card.id"
        :to="`/exercises/${card.id}/history`"
        class="rounded-2xl bg-s1 border border-line p-3 min-w-0"
      >
        <div class="text-[11px] text-mu truncate">{{ card.name }}</div>
        <div class="text-lg font-bold text-tx">
          {{ card.best !== null ? formatNum(card.best) : '—' }}
          <span v-if="card.delta !== null && card.delta > 0" class="text-xs text-ok">▲{{ formatNum(card.delta) }}</span>
          <span v-else-if="card.delta !== null" class="text-xs text-mu">=</span>
        </div>
      </RouterLink>
      <div class="rounded-2xl bg-s1 border border-line p-3">
        <div class="text-[11px] text-mu">{{ t('progress.frequency') }}</div>
        <div class="text-lg font-bold text-tx" data-testid="frequency">
          {{ frequencyPerWeek ?? '—' }}<span class="text-xs text-mu">{{ t('progress.per_week') }}</span>
        </div>
      </div>
    </div>

    <!-- Workout feed -->
    <div class="mt-5 mb-2 flex items-center justify-between gap-3">
      <span class="text-xs text-mu">{{ t('progress.feed_title') }}</span>
      <select
        :value="historyStore.programFilter ?? ''"
        class="max-w-[60%] px-3 py-1.5 border border-line rounded-lg text-xs focus:outline-none focus:ring-2 focus:ring-acc focus:border-transparent bg-s1 text-tx"
        @change="onFilterChange"
      >
        <option value="">{{ t('history.all_programs') }}</option>
        <option
          v-for="program in programsStore.programs"
          :key="program.id"
          :value="program.id"
        >
          {{ program.name }}
        </option>
      </select>
    </div>

    <!-- Loading state (initial load) -->
    <div v-if="initialLoading" class="flex items-center justify-center py-12">
      <div class="h-6 w-6 border-2 border-acc border-t-transparent rounded-full animate-spin"></div>
      <span class="ml-3 text-sm text-mu">{{ t('history.loading') }}</span>
    </div>

    <!-- Empty state -->
    <div v-else-if="historyStore.workouts.length === 0" class="text-center py-12">
      <p class="text-mu text-sm">{{ t('history.empty') }}</p>
      <p class="text-mu text-xs mt-1">{{ t('history.empty_hint') }}</p>
    </div>

    <!-- Workout list -->
    <div v-else class="space-y-3">
      <WorkoutCard
        v-for="workout in historyStore.workouts"
        :key="workout.id"
        :workout="workout"
        :expanded="expandedIds.has(workout.id)"
        :program-name="getProgramName(workout.program_id)"
        @toggle="toggleExpand(workout.id)"
        @delete="onDeleteWorkout(workout.id)"
        @view-version="onViewVersion"
      />

      <!-- Load more button -->
      <div v-if="historyStore.hasMore" class="flex justify-center pt-2 pb-4">
        <button
          class="px-4 py-2 text-sm font-medium text-acct hover:text-tx hover:bg-acc/10 rounded-lg transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
          :disabled="historyStore.loading"
          @click="loadMore"
        >
          {{ historyStore.loading ? t('history.loading_more') : t('history.load_more') }}
        </button>
      </div>
    </div>

    <ProgramVersionModal
      v-if="viewingVersion"
      :program-id="viewingVersion.programId"
      :version="viewingVersion.version"
      @close="viewingVersion = null"
    />
  </div>
</template>
