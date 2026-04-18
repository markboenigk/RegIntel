<template>
  <div class="flex-1 overflow-y-auto p-8">
    <div class="max-w-6xl mx-auto flex flex-col gap-6">
      <section v-if="loading" class="text-sm text-slate-500">Loading analytics…</section>

      <!-- Dashboard-style KPIs: Total, Recent 30d, Violations, Repeat Offenders, Repeat Rate -->
      <section class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-4">
        <article class="bg-white dark:bg-[#1E2530] p-5 rounded-lg shadow-sm border border-slate-200 dark:border-slate-700">
          <p class="text-xs font-bold text-slate-500 uppercase tracking-wider">Total Warning Letters</p>
          <p class="text-3xl font-mono mt-2 text-slate-800 dark:text-slate-100">{{ formatInt(summary?.total_letters ?? data.total_letters) }}</p>
        </article>
        <article class="bg-white dark:bg-[#1E2530] p-5 rounded-lg shadow-sm border border-slate-200 dark:border-slate-700">
          <p class="text-xs font-bold text-slate-500 uppercase tracking-wider">New in Last 30 Days</p>
          <p class="text-3xl font-mono mt-2 text-slate-800 dark:text-slate-100">{{ formatInt(summary?.recent_30d ?? 0) }}</p>
        </article>
        <article class="bg-white dark:bg-[#1E2530] p-5 rounded-lg shadow-sm border border-slate-200 dark:border-slate-700">
          <p class="text-xs font-bold text-slate-500 uppercase tracking-wider">Violations</p>
          <p class="text-3xl font-mono mt-2 text-slate-800 dark:text-slate-100">{{ formatInt(topViolationsCount) }}</p>
          <p class="text-xs text-slate-500 mt-0.5">types</p>
        </article>
        <article class="bg-white dark:bg-[#1E2530] p-5 rounded-lg shadow-sm border border-slate-200 dark:border-slate-700">
          <p class="text-xs font-bold text-slate-500 uppercase tracking-wider">Repeat Offenders</p>
          <p class="text-3xl font-mono mt-2 text-slate-800 dark:text-slate-100">{{ formatInt(summary?.repeat_offenders ?? data.repeat_offenders) }}</p>
        </article>
        <article class="bg-white dark:bg-[#1E2530] p-5 rounded-lg shadow-sm border border-slate-200 dark:border-slate-700">
          <p class="text-xs font-bold text-slate-500 uppercase tracking-wider">Repeat Rate</p>
          <p class="text-3xl font-mono mt-2 text-slate-800 dark:text-slate-100">{{ formatPct(data.repeat_rate_pct) }}</p>
        </article>
      </section>

      <section class="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <article class="bg-white dark:bg-[#1E2530] p-6 rounded-lg shadow-sm border border-slate-200 dark:border-slate-700">
          <h2 class="text-base font-bold text-slate-800 dark:text-white mb-4">Top Subjects</h2>
          <div v-if="data.subject_top?.length" class="space-y-2">
            <div v-for="s in data.subject_top" :key="s.subject" class="space-y-1">
              <div class="flex justify-between text-sm">
                <span class="text-slate-700 dark:text-slate-200 truncate pr-2">{{ s.subject }}</span>
                <span class="mono-text text-slate-500">{{ s.count }}</span>
              </div>
              <div class="h-2 rounded bg-slate-100 dark:bg-slate-800 overflow-hidden">
                <div class="h-full bg-[#1A2B49]" :style="{ width: `${barWidth(s.count, maxSubjectCount)}%` }"></div>
              </div>
            </div>
          </div>
          <p v-else class="text-slate-500 text-sm">No subject data.</p>
        </article>

        <article class="bg-white dark:bg-[#1E2530] p-6 rounded-lg shadow-sm border border-slate-200 dark:border-slate-700">
          <h2 class="text-base font-bold text-slate-800 dark:text-white mb-4">Top Offices</h2>
          <div v-if="data.office_top?.length" class="space-y-2">
            <div v-for="o in data.office_top" :key="o.issuing_office" class="space-y-1">
              <div class="flex justify-between text-sm">
                <span class="text-slate-700 dark:text-slate-200 truncate pr-2">{{ o.issuing_office }}</span>
                <span class="mono-text text-slate-500">{{ o.count }}</span>
              </div>
              <div class="h-2 rounded bg-slate-100 dark:bg-slate-800 overflow-hidden">
                <div class="h-full bg-amber-500" :style="{ width: `${barWidth(o.count, maxOfficeCount)}%` }"></div>
              </div>
            </div>
          </div>
          <p v-else class="text-slate-500 text-sm">No office data.</p>
        </article>
      </section>

      <section class="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <article class="bg-white dark:bg-[#1E2530] p-6 rounded-lg shadow-sm border border-slate-200 dark:border-slate-700">
          <h2 class="text-base font-bold text-slate-800 dark:text-white mb-3">Top Companies</h2>
          <div v-if="data.company_top?.length" class="overflow-x-auto">
            <table class="w-full text-sm">
              <thead>
                <tr class="text-left text-slate-500 border-b border-slate-200 dark:border-slate-700">
                  <th class="py-2 pr-3">Company</th>
                  <th class="py-2 pr-3">Letters</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="c in data.company_top" :key="c.company_name" class="border-b border-slate-100 dark:border-slate-800">
                  <td class="py-2 pr-3 text-slate-700 dark:text-slate-200">{{ c.company_name }}</td>
                  <td class="py-2 pr-3 mono-text text-slate-500">{{ c.count }}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <p v-else class="text-slate-500 text-sm">No company data.</p>
        </article>

        <article class="bg-white dark:bg-[#1E2530] p-6 rounded-lg shadow-sm border border-slate-200 dark:border-slate-700">
          <h2 class="text-base font-bold text-slate-800 dark:text-white mb-4">Top Citations</h2>
          <div v-if="data.citation_top?.length" class="space-y-3">
            <div v-for="c in data.citation_top" :key="`${c.type}-${c.text}`" class="space-y-1">
              <div class="flex justify-between items-baseline gap-2 text-sm">
                <span class="text-slate-700 dark:text-slate-200">
                  <span class="uppercase text-[10px] font-semibold text-slate-400 mr-1">{{ c.type === 'cfr' ? '21 CFR' : 'FD&C Act' }}</span>
                  {{ c.text }}
                </span>
                <span class="mono-text text-slate-500 shrink-0">{{ c.count }}</span>
              </div>
              <p v-if="citationDescription(c)" class="text-xs text-slate-500 dark:text-slate-400 leading-snug">{{ citationDescription(c) }}</p>
              <div class="h-2 rounded bg-slate-100 dark:bg-slate-800 overflow-hidden">
                <div class="h-full bg-[#1A2B49]" :style="{ width: `${barWidth(c.count, maxCitationCount)}%` }"></div>
              </div>
            </div>
          </div>
          <p v-else class="text-slate-500 text-sm">No citation data.</p>
        </article>
      </section>

      <section class="grid grid-cols-1 lg:grid-cols-2 gap-4 mt-4">
        <article class="bg-white dark:bg-[#1E2530] p-6 rounded-lg shadow-sm border border-slate-200 dark:border-slate-700">
          <h2 class="text-base font-bold text-slate-800 dark:text-white mb-4">Top Product Types</h2>
          <div v-if="data.product_type_top?.length" class="space-y-2">
            <div v-for="pt in data.product_type_top" :key="pt.product_type" class="space-y-1">
              <div class="flex justify-between text-sm">
                <span class="text-slate-700 dark:text-slate-200 truncate pr-2">{{ pt.product_type }}</span>
                <span class="mono-text text-slate-500">{{ pt.count }}</span>
              </div>
              <div class="h-2 rounded bg-slate-100 dark:bg-slate-800 overflow-hidden">
                <div class="h-full bg-emerald-600 dark:bg-emerald-500" :style="{ width: `${barWidth(pt.count, maxProductTypeCount)}%` }"></div>
              </div>
            </div>
          </div>
          <p v-else class="text-slate-500 text-sm">No product type data.</p>
        </article>
      </section>

      <p v-if="error" class="text-sm text-accent-alert">{{ error }}</p>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { useApi } from '../composables/useApi'

const { fetchAnalyticsExtended, fetchAnalyticsSummary } = useApi()

const loading = ref(false)
const error = ref('')
const summary = ref(null)
const data = ref({
  total_letters: 0,
  repeat_offenders: 0,
  repeat_rate_pct: 0,
  subject_top: [],
  office_top: [],
  company_top: [],
  citation_top: [],
  product_type_top: [],
})

// Citation descriptions: key = leading number from citation text (e.g. "211.192" → "211", "501" → "501").
// Add or edit entries below to show plain-English text under each citation (e.g. 905, 910).
const CITATION_DESCRIPTIONS = {
  // FD&C Act (21 USC) – key sections
  '201': 'Definitions (e.g., drug, device, food, cosmetic)',
  '301': 'Prohibited acts (violations of the Act)',
  '501': 'Adulterated drugs and devices',
  '502': 'Misbranded drugs and devices',
  '505': 'New drug approval requirements',
  '510': 'Registration of producers of drugs and devices',
  '513': 'Device classification',
  '704': 'Inspections',
  '805': 'Postmarket surveillance',
  '905': 'Tobacco product registration and listing',
  '910': 'Tobacco product review and marketing (PMTA)',

  // 21 CFR – common parts
  '111': 'cGMP for dietary supplements',
  '210': 'cGMP in manufacturing, processing, packing, or holding of drugs; general',
  '211': 'cGMP for finished pharmaceuticals',
  '211.34': 'Consultants (cGMP for finished pharmaceuticals)',
  '803': 'Medical device reporting (MDR)',
  '806': 'Medical device reporting (corrections/removals)',
  '820': 'Quality System Regulation (medical devices)',
  '1271': 'Human cells, tissues, and cellular/tissue-based products',
};

const maxSubjectCount = computed(() => Math.max(1, ...(data.value.subject_top || []).map(s => Number(s.count || 0))))
const maxOfficeCount = computed(() => Math.max(1, ...(data.value.office_top || []).map(s => Number(s.count || 0))))
const maxCitationCount = computed(() => Math.max(1, ...(data.value.citation_top || []).map(c => Number(c.count || 0))))
const maxProductTypeCount = computed(() => Math.max(1, ...(data.value.product_type_top || []).map(pt => Number(pt.count || 0))))
const topViolationsCount = computed(() => {
  const tv = summary.value?.top_violations
  return Array.isArray(tv) ? tv.length : 0
})

function formatInt(value) {
  return new Intl.NumberFormat('en-US').format(Number(value || 0))
}

function formatPct(value) {
  return `${Number(value || 0).toFixed(1)}%`
}

function barWidth(value, max) {
  if (!max) return 0
  return Math.max(6, (Number(value || 0) / max) * 100)
}

/** Return short description for a citation (e.g. "501" -> adulteration). Normalizes text to section/part number. */
function citationDescription(c) {
  if (!c?.text) return ''
  const raw = String(c.text).trim()
  const type = (c.type || '').toLowerCase()
  // Match leading number(s) and optional subparts: "211.192" -> 211, "501" -> 501, "201(g)(1)" -> 201
  const match = raw.match(/^(\d+)/)
  const key = match ? match[1] : raw
  return CITATION_DESCRIPTIONS[key] || ''
}

async function loadAnalytics() {
  loading.value = true
  error.value = ''
  try {
    const [summaryPayload, extendedPayload] = await Promise.all([
      fetchAnalyticsSummary(),
      fetchAnalyticsExtended(),
    ])
    summary.value = summaryPayload
    data.value = {
      ...data.value,
      ...extendedPayload,
      subject_top: extendedPayload?.subject_top || [],
      office_top: extendedPayload?.office_top || [],
      company_top: extendedPayload?.company_top || [],
      citation_top: extendedPayload?.citation_top || [],
      product_type_top: extendedPayload?.product_type_top || [],
    }
  } catch (e) {
    error.value = e.message || 'Failed to load analytics'
  } finally {
    loading.value = false
  }
}

onMounted(loadAnalytics)
</script>
