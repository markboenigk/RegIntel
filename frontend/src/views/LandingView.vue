<template>
  <div class="min-h-screen bg-background-light font-display">

    <!-- Nav -->
    <nav class="absolute top-0 left-0 right-0 z-10 flex items-center justify-between px-6 py-4 lg:px-12">
      <div class="flex items-center gap-2">
        <div class="flex h-8 w-8 items-center justify-center rounded bg-secondary">
          <span class="text-sm font-bold text-white font-sans">R</span>
        </div>
        <span class="text-lg font-semibold text-white tracking-tight">RegIntel</span>
      </div>
      <div class="flex items-center gap-6">
        <router-link to="/app" class="text-sm font-medium text-white/70 hover:text-white transition-colors">Warning Letters</router-link>
        <router-link to="/analytics" class="text-sm font-medium text-white/70 hover:text-white transition-colors">Analytics</router-link>
      </div>
    </nav>

    <!-- Hero -->
    <section class="relative bg-primary text-white overflow-hidden">
      <!-- subtle grid overlay -->
      <div
        class="absolute inset-0 opacity-[0.03]"
        style="background-image: linear-gradient(white 1px, transparent 1px), linear-gradient(90deg, white 1px, transparent 1px); background-size: 60px 60px;"
      />
      <div class="relative max-w-5xl mx-auto px-6 pt-32 pb-20 lg:pt-40 lg:pb-28 text-center">
        <h1 class="hero-title text-4xl md:text-5xl lg:text-[56px] leading-[1.1] font-serif">
          FDA Warning Letter Intelligence,<br />
          Built for Regulatory Professionals.
        </h1>
        <p class="hero-subtitle mt-6 max-w-2xl mx-auto text-base md:text-lg leading-relaxed text-white/70">
          RegIntel parses, structures, and surfaces FDA enforcement actions in real time — so compliance teams can monitor risk, track violations, and respond faster.
        </p>
        <div class="hero-cta mt-8 flex items-center justify-center gap-4 flex-wrap">
          <router-link
            to="/app"
            class="inline-flex items-center gap-2 px-6 py-3 bg-secondary hover:bg-secondary-hover text-white text-sm font-medium rounded transition-colors"
          >
            Enter Dashboard
            <span class="material-symbols-outlined text-[18px]">arrow_forward</span>
          </router-link>
          <router-link
            to="/analytics"
            class="inline-flex items-center px-6 py-3 border border-white/20 text-white/90 hover:bg-white/10 hover:text-white text-sm font-medium rounded transition-colors"
          >
            View Analytics
          </router-link>
        </div>
      </div>
    </section>

    <!-- Stats Row -->
    <section class="stats-row relative -mt-8 z-10 max-w-4xl mx-auto px-6">
      <div class="grid grid-cols-1 md:grid-cols-3 gap-4">
        <div
          v-for="stat in stats"
          :key="stat.label"
          class="bg-white rounded-lg border border-slate-200 p-5 shadow-md text-center"
        >
          <p class="text-3xl font-semibold text-slate-900">
            {{ stat.display }}{{ stat.suffix }}
          </p>
          <p class="mt-1 text-xs font-medium uppercase tracking-[0.04em] text-slate-500">{{ stat.label }}</p>
        </div>
      </div>
    </section>

    <!-- Features -->
    <section class="max-w-5xl mx-auto px-6 py-20">
      <div class="grid grid-cols-1 md:grid-cols-3 gap-8">
        <div v-for="f in features" :key="f.title" class="text-center md:text-left">
          <div class="inline-flex items-center justify-center w-10 h-10 rounded-lg bg-secondary/10 mb-4">
            <span class="material-symbols-outlined text-secondary text-[22px]">{{ f.icon }}</span>
          </div>
          <h3 class="text-lg font-serif text-slate-900">{{ f.title }}</h3>
          <p class="mt-2 text-sm text-slate-500 leading-relaxed">{{ f.description }}</p>
        </div>
      </div>
    </section>

    <!-- Why RegIntel Exists -->
    <section class="bg-slate-50 border-t border-slate-200">
      <div class="max-w-5xl mx-auto px-6 py-20">
        <h2 class="text-2xl md:text-3xl font-serif text-slate-900 text-center mb-4">Why RegIntel Exists</h2>
        <p class="text-sm text-slate-500 text-center max-w-2xl mx-auto mb-12">
          FDA enforcement data is public but inaccessible. RegIntel turns unstructured regulatory documents into structured, searchable intelligence.
        </p>
        <div class="grid grid-cols-1 md:grid-cols-3 gap-8">
          <div
            v-for="item in backgroundItems"
            :key="item.title"
            class="bg-white rounded-lg border border-slate-200 p-6"
          >
            <div class="inline-flex items-center justify-center w-10 h-10 rounded-lg bg-secondary/10 mb-4">
              <span class="material-symbols-outlined text-secondary text-[22px]">{{ item.icon }}</span>
            </div>
            <h3 class="text-base font-serif text-slate-900 mb-2">{{ item.title }}</h3>
            <p class="text-sm text-slate-500 leading-relaxed">{{ item.description }}</p>
          </div>
        </div>
      </div>
    </section>

    <!-- Footer -->
    <footer class="bg-primary text-white py-8">
      <div class="max-w-5xl mx-auto px-6 flex items-center justify-between flex-wrap gap-4">
        <div class="flex items-center gap-2">
          <div class="flex h-6 w-6 items-center justify-center rounded bg-secondary">
            <span class="text-[10px] font-bold text-white">R</span>
          </div>
          <span class="text-sm text-white/60">Built by Mark Boenigk</span>
        </div>
        <div class="flex items-center gap-4">
          <a href="https://github.com/markboenigk" target="_blank" rel="noopener" class="text-white/50 hover:text-white transition-colors">
            <span class="material-symbols-outlined text-[20px]">code</span>
          </a>
        </div>
      </div>
    </footer>

  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { useApi } from '../composables/useApi.js'

const { fetchAnalyticsSummary, fetchAnalyticsExtended } = useApi()

const stats = ref([
  { value: 0, display: 0, label: 'Warning Letters Tracked', suffix: '' },
  { value: 0, display: 0, label: 'New in Last 30 Days', suffix: '' },
  { value: 0, display: 0, label: 'Repeat Offender Rate', suffix: '%' },
])

const features = [
  {
    icon: 'description',
    title: 'Structured Intelligence',
    description: 'Every warning letter parsed into violations, citations, required actions, and enforcement outcomes.',
  },
  {
    icon: 'bar_chart',
    title: 'Trend Analytics',
    description: 'Understand which violation types are rising, which FDA offices are most active, and who the repeat offenders are.',
  },
  {
    icon: 'bolt',
    title: 'Real-Time Feed',
    description: 'New letters surfaced within hours of FDA posting. Search, filter, and sort by company, violation type, or date.',
  },
]

const backgroundItems = [
  {
    icon: 'shield',
    title: 'Why FDA Warning Letters Matter',
    description: 'Warning letters are one of the FDA\'s primary enforcement tools. They notify companies of significant regulatory violations and require corrective action — often within 15 working days. Failure to respond can lead to product seizures, injunctions, consent decrees, and criminal prosecution.',
  },
  {
    icon: 'search',
    title: 'The Problem with FDA\'s Current System',
    description: 'The FDA publishes warning letters as individual web pages with no structured data, no filtering, and no trend analysis. Regulatory professionals spend hours manually reviewing letters, extracting violations, and tracking patterns across thousands of documents.',
  },
  {
    icon: 'notifications',
    title: 'How RegIntel Solves This',
    description: 'RegIntel automatically parses every FDA warning letter into structured data — extracting companies, violation types, CFR citations, required actions, and response deadlines. This transforms raw enforcement documents into actionable regulatory intelligence.',
  },
]

function animateCounter(stat, duration = 1500) {
  const start = performance.now()
  const end = stat.value
  function step(now) {
    const progress = Math.min((now - start) / duration, 1)
    const eased = 1 - Math.pow(1 - progress, 3)
    const raw = eased * end
    stat.display = Number.isInteger(end) ? Math.round(raw) : Math.round(raw * 10) / 10
    if (progress < 1) requestAnimationFrame(step)
  }
  requestAnimationFrame(step)
}

onMounted(async () => {
  // Fetch live stats from the API
  try {
    const [summary, extended] = await Promise.all([
      fetchAnalyticsSummary(),
      fetchAnalyticsExtended(),
    ])
    stats.value[0].value = summary?.total_letters ?? 0
    stats.value[1].value = summary?.recent_30d ?? 0
    stats.value[2].value = Math.round((extended?.repeat_rate_pct ?? 0) * 10) / 10
  } catch (e) {
    console.error('Failed to load landing stats:', e)
  }

  // Animate counters once stats are in the viewport
  const observer = new IntersectionObserver(
    (entries) => {
      if (entries[0].isIntersecting) {
        stats.value.forEach(s => animateCounter(s))
        observer.disconnect()
      }
    },
    { threshold: 0.3 }
  )
  const el = document.querySelector('.stats-row')
  if (el) observer.observe(el)
  else stats.value.forEach(s => animateCounter(s))
})
</script>

<style scoped>
/* Entrance animations */
.hero-title {
  animation: fadeUp 0.6s ease both;
}
.hero-subtitle {
  animation: fadeUp 0.6s 0.15s ease both;
}
.hero-cta {
  animation: fadeUp 0.6s 0.3s ease both;
}

@keyframes fadeUp {
  from { opacity: 0; transform: translateY(20px); }
  to   { opacity: 1; transform: translateY(0); }
}
</style>
