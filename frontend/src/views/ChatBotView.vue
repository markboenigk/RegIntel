<template>
  <div class="flex flex-col h-full" style="background: #f6f7f8;">

    <!-- Controls Bar -->
    <div class="flex-shrink-0 bg-white border-b border-slate-200 px-6 py-3 flex items-center gap-4 flex-wrap">
      <!-- Letter selector -->
      <div class="flex-1 min-w-0 max-w-sm">
        <!-- Search input -->
        <div class="relative">
          <div class="absolute inset-y-0 left-0 pl-2.5 flex items-center pointer-events-none">
            <span class="material-symbols-outlined text-slate-400 text-[16px]">search</span>
          </div>
          <input
            v-model="searchQuery"
            @input="onSearchInput"
            type="text"
            placeholder="Search letters…"
            class="w-full text-sm border border-slate-200 rounded-lg pl-8 pr-3 py-1.5 text-slate-700 bg-white placeholder-slate-400 focus:outline-none focus:ring-2 focus:ring-[#007aff]/30 focus:border-[#007aff]"
            :disabled="chatStore.lettersLoading"
          />
          <button
            v-if="searchQuery"
            @click="clearSearch"
            class="absolute inset-y-0 right-0 pr-2.5 flex items-center text-slate-400 hover:text-slate-600"
          >
            <span class="material-symbols-outlined text-[14px]">close</span>
          </button>
        </div>

        <!-- Letter list panel -->
        <div
          class="mt-1 border border-slate-200 rounded-lg bg-white shadow-md overflow-hidden"
          style="max-height: 280px;"
        >
          <div v-if="chatStore.lettersLoading" class="flex items-center justify-center py-8 text-sm text-slate-400">
            Loading…
          </div>

          <div v-else-if="chatStore.letters.length === 0" class="flex flex-col items-center justify-center py-8 gap-2">
            <span class="material-symbols-outlined text-slate-300 text-3xl">search_off</span>
            <p class="text-xs text-slate-400">
              {{ searchQuery ? 'No letters match your search' : 'No letters available' }}
            </p>
          </div>

          <div v-else class="overflow-y-auto" style="max-height: 220px;">
            <button
              v-for="letter in chatStore.letters"
              :key="letter.warning_letter_url_id"
              @click="selectLetterById(letter)"
              class="w-full text-left px-3 py-2.5 border-b border-slate-50 last:border-0 hover:bg-slate-50 transition-colors"
              :class="chatStore.selectedLetter?.warning_letter_url_id === letter.warning_letter_url_id ? 'bg-[#007aff]/5' : ''"
            >
              <div class="flex items-start justify-between gap-2">
                <div class="min-w-0 flex-1">
                  <p class="text-sm font-medium text-slate-800 truncate">{{ letter.company_name }}</p>
                  <p class="text-xs text-slate-400 mt-0.5 line-clamp-1">
                    {{ letter.subject || 'Warning Letter' }}
                  </p>
                </div>
                <span class="text-[11px] text-slate-400 flex-shrink-0 mt-0.5">
                  {{ formatDate(letter.letter_issue_date || letter.posted_date) }}
                </span>
              </div>
              <div v-if="chatStore.selectedLetter?.warning_letter_url_id === letter.warning_letter_url_id" class="flex items-center gap-1 mt-1">
                <span class="h-1.5 w-1.5 rounded-full bg-[#007aff]"></span>
                <span class="text-[11px] text-[#007aff] font-medium">Selected</span>
              </div>
            </button>
          </div>

          <div v-if="chatStore.hasMoreLetters && chatStore.letters.length > 0 && !chatStore.lettersLoading" class="border-t border-slate-100">
            <button
              @click="loadMoreLetters"
              :disabled="isLoadingMore"
              class="w-full text-xs text-[#007aff] hover:text-[#0070e0] py-2 text-center transition-colors disabled:opacity-50"
            >
              {{ isLoadingMore ? 'Loading…' : 'Load more letters' }}
            </button>
          </div>
        </div>

        <p v-if="chatStore.lettersError" class="text-xs text-red-500 mt-1">
          {{ chatStore.lettersError }}
        </p>
      </div>

      <div class="ml-auto flex items-center gap-2">
        <span
          v-if="chatStore.selectedLetter"
          class="hidden sm:flex items-center gap-1.5 text-xs text-slate-500 bg-slate-100 rounded-full px-3 py-1"
        >
          <span class="material-symbols-outlined text-[14px]">description</span>
          {{ chatStore.selectedLetter.company_name }}
        </span>
        <button
          v-if="chatStore.messages.length > 0"
          @click="clearConversation"
          class="text-xs text-slate-400 hover:text-slate-600 flex items-center gap-1 px-3 py-1.5 rounded-lg hover:bg-slate-100 transition-colors"
        >
          <span class="material-symbols-outlined text-[14px]">delete_sweep</span>
          Clear
        </button>
      </div>
    </div>

    <!-- Chat Panel -->
    <ChatPanel class="flex-1 min-h-0" />

  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { useChatStore } from '../stores/chatStore'
import { useChat } from '../composables/useChat'
import { useApi } from '../composables/useApi'
import ChatPanel from '../components/chat/ChatPanel.vue'

const chatStore = useChatStore()
const { selectLetter, clearConversation } = useChat()
const { fetchLetters } = useApi()

const isLoadingMore = ref(false)
const searchQuery = ref('')
let searchDebounceTimer = null

function formatDate(dateStr) {
  if (!dateStr) return ''
  try {
    return new Date(dateStr).toLocaleDateString('en-US', { year: 'numeric', month: 'short', day: 'numeric' })
  } catch {
    return dateStr
  }
}

function selectLetterById(letter) {
  selectLetter(letter)
}

async function loadLetters(query = '') {
  chatStore.setLettersLoading(true)
  chatStore.setLettersError(null)
  try {
    chatStore.setIsSearching(!!query)
    const params = { page_size: 20 }
    if (query) params.search = query
    const data = await fetchLetters(params)
    const letterList = Array.isArray(data) ? data : (data.letters || [])
    const token = data.next_token || null
    chatStore.setLetters(letterList, token)
  } catch (e) {
    console.error('Failed to load letters:', e)
    chatStore.setLettersError(e.message)
  } finally {
    chatStore.setLettersLoading(false)
    chatStore.setIsSearching(false)
  }
}

function onSearchInput() {
  clearTimeout(searchDebounceTimer)
  searchDebounceTimer = setTimeout(() => {
    const query = searchQuery.value.trim()
    chatStore.setSearchQuery(query)
    chatStore.clearLetters()
    loadLetters(query)
  }, 300)
}

function clearSearch() {
  searchQuery.value = ''
  chatStore.resetLetterSearch()
  loadLetters()
}

async function loadMoreLetters() {
  if (!chatStore.hasMoreLetters || isLoadingMore.value) return
  isLoadingMore.value = true
  chatStore.setLettersError(null)
  try {
    const query = searchQuery.value.trim()
    const params = { page_size: 20, next_token: chatStore.nextToken }
    if (query) params.search = query
    const data = await fetchLetters(params)
    const letterList = Array.isArray(data) ? data : (data.letters || [])
    const token = data.next_token || null
    chatStore.appendLetters(letterList, token)
  } catch (e) {
    console.error('Failed to load more letters:', e)
    chatStore.setLettersError(e.message)
  } finally {
    isLoadingMore.value = false
  }
}

onMounted(() => {
  loadLetters()
})
</script>

<style scoped>
.line-clamp-1 {
  display: -webkit-box;
  -webkit-line-clamp: 1;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
</style>
