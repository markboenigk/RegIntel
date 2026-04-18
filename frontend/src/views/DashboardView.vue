<template>
  <div class="flex flex-col h-full overflow-hidden">
      <!-- Top Bar / Header -->
      <header class="h-16 bg-white dark:bg-[#1A2230] border-b border-slate-200 dark:border-slate-700 flex items-center justify-between px-8 flex-shrink-0 z-10 shadow-sm">
        <div class="flex items-center gap-4 text-slate-500 w-full max-w-2xl">
          <span class="material-symbols-outlined text-slate-400 flex-shrink-0" aria-hidden="true">search</span>
          <input 
            v-model="filters.company_name" 
            @input="onSearchInput"
            @keyup.enter="applyFiltersNow"
            class="bg-transparent border-none focus:ring-0 text-sm w-full text-slate-800 dark:text-slate-200 placeholder:text-slate-400 font-display" 
            placeholder="Search by company name (any case)…" 
            type="text"
            aria-label="Search by company name"
          />
        </div>
        <div class="flex items-center gap-2">
          <select 
            v-model="filters.subject" 
            @change="applyFiltersNow"
            class="text-xs border border-slate-200 dark:border-slate-700 rounded px-2 py-1.5 bg-white dark:bg-[#1E2530] text-slate-700 dark:text-slate-300 font-display min-w-[140px]"
            aria-label="Filter by violation category"
          >
            <option value="">All violation categories</option>
            <option v-for="s in distinctSubjects" :key="s" :value="s">{{ s }}</option>
          </select>
          <select 
            v-model="filters.product_type" 
            @change="applyFiltersNow"
            class="text-xs border border-slate-200 dark:border-slate-700 rounded px-2 py-1.5 bg-white dark:bg-[#1E2530] text-slate-700 dark:text-slate-300 font-display min-w-[140px]"
            aria-label="Filter by product type"
          >
            <option value="">All product types</option>
            <option v-for="pt in distinctProductTypes" :key="pt" :value="pt">{{ pt.toUpperCase() }}</option>
            <option value="other">OTHER</option>
          </select>
          <button @click="applyFiltersNow" class="flex items-center gap-2 px-3 py-1.5 rounded border border-slate-200 dark:border-slate-700 text-xs font-medium text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800 transition-colors">
            <span class="material-symbols-outlined text-[16px]">search</span>
            Search
          </button>
          <button @click="clearFilters" class="flex items-center gap-2 px-3 py-1.5 rounded border border-slate-200 dark:border-slate-700 text-xs font-medium text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800 transition-colors">
            <span class="material-symbols-outlined text-[16px]">clear</span>
            Clear
          </button>
        </div>
      </header>

      <!-- Scrollable Content -->
      <div class="flex-1 overflow-y-auto p-8 relative">
        <div class="max-w-6xl mx-auto flex flex-col gap-8">
          
          <!-- KPI Section -->
          <section class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
            <!-- KPI Card 1: Total Warning Letters -->
            <div class="bg-white dark:bg-[#1E2530] p-6 rounded-lg shadow-sm border border-slate-200 dark:border-slate-700 flex flex-col justify-between h-32 group hover:border-accent-alert/30 transition-colors cursor-default">
              <div class="flex justify-between items-start">
                <span class="text-xs font-bold text-slate-500 uppercase tracking-wider">Total Warning Letters</span>
                <span class="material-symbols-outlined text-accent-alert text-[20px]">warning</span>
              </div>
              <div class="flex items-baseline gap-2">
                <span class="text-4xl font-mono font-medium text-accent-alert">{{ summary?.total_letters ?? 0 }}</span>
              </div>
            </div>
            <!-- KPI Card 2: New in Last 30 Days -->
            <div class="bg-white dark:bg-[#1E2530] p-6 rounded-lg shadow-sm border border-slate-200 dark:border-slate-700 flex flex-col justify-between h-32 group hover:border-accent-alert/30 transition-colors cursor-default">
              <div class="flex justify-between items-start">
                <span class="text-xs font-bold text-slate-500 uppercase tracking-wider">New in Last 30 Days</span>
                <span class="material-symbols-outlined text-slate-400 text-[20px]">schedule</span>
              </div>
              <div class="flex items-baseline gap-2">
                <span class="text-4xl font-mono font-medium text-slate-700 dark:text-slate-200">{{ summary?.recent_30d ?? 0 }}</span>
              </div>
            </div>
            <!-- KPI Card 3: Violations (distinct types) -->
            <div class="bg-white dark:bg-[#1E2530] p-6 rounded-lg shadow-sm border border-slate-200 dark:border-slate-700 flex flex-col justify-between h-32 group hover:border-accent-alert/30 transition-colors cursor-default">
              <div class="flex justify-between items-start">
                <span class="text-xs font-bold text-slate-500 uppercase tracking-wider">Violations</span>
                <span class="material-symbols-outlined text-slate-400 text-[20px]">gavel</span>
              </div>
              <div class="flex items-baseline gap-2">
                <span class="text-4xl font-mono font-medium text-slate-700 dark:text-slate-200">{{ topViolationsCount }}</span>
                <span class="text-sm text-slate-500">types</span>
              </div>
            </div>
            <!-- KPI Card 4: Repeat Offenders -->
            <div class="bg-white dark:bg-[#1E2530] p-6 rounded-lg shadow-sm border border-slate-200 dark:border-slate-700 flex flex-col justify-between h-32 group hover:border-accent-alert/30 transition-colors cursor-default">
              <div class="flex justify-between items-start">
                <span class="text-xs font-bold text-slate-500 uppercase tracking-wider">Repeat Offenders</span>
                <span class="material-symbols-outlined text-slate-400 text-[20px]">replay</span>
              </div>
              <div class="flex items-baseline gap-2">
                <span class="text-4xl font-mono font-medium text-slate-700 dark:text-slate-200">{{ summary?.repeat_offenders ?? 0 }}</span>
              </div>
            </div>
          </section>
          
          <!-- Filters & Context -->
          <div class="flex items-center justify-between pb-2 border-b border-slate-200 dark:border-slate-700">
            <h2 class="text-lg font-serif font-bold text-slate-800 dark:text-white">Recent Intelligence</h2>
            <div class="flex gap-2">
              <select class="form-select bg-transparent border-none text-xs font-medium text-slate-500 focus:ring-0 cursor-pointer hover:text-primary">
                <option>Sort by: Newest</option>
                <option>Sort by: Severity</option>
              </select>
            </div>
          </div>
          
          <!-- Feed Section -->
          <section class="flex flex-col gap-4">
            <div v-if="loading" class="p-8 text-center text-slate-500">Loading intelligence feed...</div>
            <div v-else-if="error" class="p-8 text-center text-accent-alert">{{ error }}</div>
            <div v-else-if="letters.length === 0" class="p-8 text-center text-slate-500">No recent intelligence found.</div>
            
            <template v-else>
              <!-- Dossier Card Loop -->
              <article v-for="(letter, index) in letters" :key="letter.warning_letter_url_id || index" class="group bg-white dark:bg-[#1E2530] rounded-lg border border-slate-200 dark:border-slate-700 shadow-sm hover:shadow-md hover:border-primary/30 transition-all p-6 relative">
                <!-- Color coded border based on index for variety, or severity if we had it -->
                <div class="absolute left-0 top-0 bottom-0 w-1 rounded-l-lg" :class="{
                  'bg-accent-alert': index % 3 === 0,
                  'bg-amber-500': index % 3 === 1,
                  'bg-blue-500': index % 3 === 2
                }"></div>
                
                <div class="flex flex-col md:flex-row gap-6">
                  <div class="flex-1">
                    <div class="flex items-center justify-between mb-2">
                      <router-link :to="{ name: 'letter-detail', params: { id: letter.warning_letter_url_id } }" class="font-serif text-xl font-bold text-slate-900 dark:text-white hover:text-primary transition-colors cursor-pointer">
                        {{ letter.company_name || 'Unknown Company' }}
                      </router-link>
                    </div>
                    
                    <div class="flex items-center gap-3 text-xs font-mono text-slate-500 mb-4 pb-4 border-b border-slate-100 dark:border-slate-800 flex-wrap">
                      <span class="flex items-center gap-1">
                        <span class="material-symbols-outlined text-[14px]">calendar_today</span> 
                        {{ letter.posted_date || 'Unknown Date' }}
                      </span>
                      <span v-if="letter.letter_issue_date" class="flex items-center gap-1">
                        <span class="text-slate-300">|</span>
                        <span>Issue: {{ letter.letter_issue_date }}</span>
                      </span>
                      <span class="text-slate-300">|</span>
                      <span>OFFICE: {{ letter.issuing_office || 'FDA' }}</span>
                    </div>
                    
                    <p class="text-sm text-slate-700 dark:text-slate-300 font-body leading-relaxed line-clamp-2" :class="(letter.first_key_violation || (letter.product_types && letter.product_types.length)) ? 'mb-2' : 'mb-4'">
                      {{ letter.subject || 'Warning Letter issued to ' + (letter.company_name || 'company') }}
                    </p>
                    <p v-if="letter.first_key_violation" class="text-xs text-slate-500 dark:text-slate-400 font-body leading-snug line-clamp-2" :class="(letter.product_types && letter.product_types.length) ? 'mb-3' : 'mb-4'">
                      {{ letter.first_key_violation }}
                    </p>
                    <div v-if="letter.product_types && letter.product_types.length" class="flex flex-wrap gap-1.5 mb-4">
                      <span v-for="pt in letter.product_types" :key="pt" class="px-2 py-0.5 rounded text-[10px] font-bold tracking-wider uppercase bg-primary/10 text-primary">
                        {{ pt }}
                      </span>
                    </div>
                    <!-- Actions on mobile -->
                    <div class="flex md:hidden items-center gap-2 mt-3 pt-3 border-t border-slate-100 dark:border-slate-800">
                      <button 
                        @click="copyBrief(letter)" 
                        :disabled="copyingBriefId === letter.warning_letter_url_id"
                        class="text-xs font-medium text-slate-600 dark:text-slate-400 hover:text-primary flex items-center gap-1"
                      >
                        <span class="material-symbols-outlined text-[16px]">content_copy</span>
                        Copy brief
                      </button>
                    </div>
                  </div>
                  
                  <div class="hidden md:flex flex-col items-end justify-between min-w-[120px] gap-2">
                    <button 
                      @click="copyBrief(letter)" 
                      :disabled="copyingBriefId === letter.warning_letter_url_id"
                      class="h-8 w-8 rounded-full hover:bg-slate-100 dark:hover:bg-slate-700 flex items-center justify-center text-slate-400 transition-colors"
                      title="Copy brief"
                    >
                      <span class="material-symbols-outlined text-[20px]">content_copy</span>
                    </button>
                    <div v-if="letter.warning_letter_url" class="flex flex-col items-end gap-1.5">
                      <a :href="fdaLetterUrl(letter.warning_letter_url)" target="_blank" rel="noopener noreferrer" class="text-xs font-medium text-slate-500 hover:text-primary flex items-center gap-1">
                        <span class="material-symbols-outlined text-[14px]">open_in_new</span>
                        FDA source
                      </a>
                    </div>
                  </div>
                </div>
              </article>
            </template>
            
          </section>
          
          <div v-if="nextToken" class="flex justify-center py-8">
            <button 
              @click="loadMore"
              :disabled="loadingMore"
              class="text-sm font-medium text-slate-500 hover:text-primary transition-colors flex items-center gap-2"
            >
              {{ loadingMore ? 'Loading...' : 'Load More Entries' }}
              <span v-if="!loadingMore" class="material-symbols-outlined text-[18px]">expand_more</span>
            </button>
          </div>
          
        </div>
      </div>

    <!-- Toast: Brief copied -->
    <div v-if="toastMessage" class="fixed bottom-6 right-8 px-4 py-2 rounded-lg bg-slate-800 dark:bg-slate-700 text-white text-sm font-medium shadow-lg z-50 flex items-center gap-2">
      <span class="material-symbols-outlined text-[18px]">check_circle</span>
      {{ toastMessage }}
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { useApi } from '../composables/useApi'

const { fetchLettersList, fetchAnalyticsSummary, fetchLetterDetail } = useApi()

const SEARCH_DEBOUNCE_MS = 400

const summary = ref(null)
const letters = ref([])
const nextToken = ref(null)
const loading = ref(true)
const loadingMore = ref(false)
const error = ref(null)
const toastMessage = ref('')
const copyingBriefId = ref(null)
let searchDebounceTimer = null

const filters = ref({
  company_name: '',
  issuing_office: '',
  subject: '',
  product_type: ''
})

function onSearchInput() {
  if (searchDebounceTimer) clearTimeout(searchDebounceTimer)
  searchDebounceTimer = setTimeout(() => applyFilters(), SEARCH_DEBOUNCE_MS)
}

function applyFiltersNow() {
  if (searchDebounceTimer) {
    clearTimeout(searchDebounceTimer)
    searchDebounceTimer = null
  }
  applyFilters()
}

const distinctSubjects = computed(() =>
  summary.value?.distinct_subjects ?? []
)
const distinctProductTypes = computed(() =>
  summary.value?.distinct_product_types ?? []
)
const topViolationsCount = computed(() => {
  const tv = summary.value?.top_violations
  return Array.isArray(tv) ? tv.length : 0
})

function buildParams(extra = {}) {
  const p = { page_size: 20, ...extra }
  if (filters.value.company_name?.trim()) p.company_name = filters.value.company_name.trim()
  if (filters.value.issuing_office?.trim()) p.issuing_office = filters.value.issuing_office.trim()
  if (filters.value.subject?.trim()) p.subject = filters.value.subject.trim()
  if (filters.value.product_type?.trim()) p.product_type = filters.value.product_type.trim()
  return p
}

const FDA_BASE_URL = 'https://www.fda.gov'
function fdaLetterUrl(raw) {
  if (!raw || typeof raw !== 'string') return ''
  const s = raw.trim()
  if (!s) return ''
  if (s.toLowerCase().startsWith('http://') || s.toLowerCase().startsWith('https://')) return s
  const path = s.startsWith('/') ? s : `/${s}`
  return `${FDA_BASE_URL}${path}`
}

function showToast(message) {
  toastMessage.value = message
  setTimeout(() => { toastMessage.value = '' }, 2500)
}

async function copyBrief(letter) {
  const id = letter?.warning_letter_url_id
  if (!id) return
  copyingBriefId.value = id
  try {
    const detail = await fetchLetterDetail(id)
    const text = detail?.executive_summary ?? ''
    if (text) {
      await navigator.clipboard.writeText(text)
      showToast('Brief copied.')
    } else {
      showToast('No executive summary available.')
    }
  } catch (e) {
    showToast('Failed to copy brief.')
  } finally {
    copyingBriefId.value = null
  }
}

async function loadLetters(next = null) {
  const params = buildParams(next ? { next_token: next } : {})
  const data = await fetchLettersList(params)
  return data
}

async function loadSummary() {
  try {
    summary.value = await fetchAnalyticsSummary()
  } catch (e) {
    console.warn('Analytics summary failed:', e)
  }
}

async function applyFilters() {
  error.value = null
  loading.value = true
  nextToken.value = null
  try {
    const data = await loadLetters()
    letters.value = data.letters || []
    nextToken.value = data.next_token || null
  } catch (e) {
    error.value = e.message || 'Failed to load letters'
    letters.value = []
  } finally {
    loading.value = false
  }
}

async function loadMore() {
  if (!nextToken.value) return
  loadingMore.value = true
  error.value = null
  try {
    const data = await loadLetters(nextToken.value)
    letters.value = [...letters.value, ...(data.letters || [])]
    nextToken.value = data.next_token || null
  } catch (e) {
    error.value = e.message || 'Failed to load more'
  } finally {
    loadingMore.value = false
  }
}

function clearFilters() {
  filters.value = {
    company_name: '',
    issuing_office: '',
    subject: '',
    product_type: ''
  }
  applyFilters()
}

onMounted(async () => {
  await loadSummary()
  await applyFilters()
})

onUnmounted(() => {
  if (searchDebounceTimer) clearTimeout(searchDebounceTimer)
})
</script>
