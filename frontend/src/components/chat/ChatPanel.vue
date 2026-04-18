<template>
  <div
    class="flex flex-col"
    :class="embedded ? 'h-full' : 'h-full'"
    :style="embedded ? 'height: 100%;' : ''"
    style="background: #f6f7f8;"
  >
    <!-- Messages Area -->
    <div ref="messagesEl" class="flex-1 overflow-y-auto px-4 py-6 space-y-6 min-h-0">

      <!-- Welcome / empty state -->
      <div v-if="localMessages.length === 0 && !loading" class="flex flex-col items-center justify-center h-full gap-4 pb-8">
        <div class="h-14 w-14 rounded-2xl bg-[#007aff] flex items-center justify-center shadow-lg">
          <span class="material-symbols-outlined text-white text-2xl">smart_toy</span>
        </div>
        <div class="text-center">
          <h2 class="text-lg font-semibold text-slate-800 font-serif">Ask RegIna</h2>
          <p class="text-sm text-slate-500 mt-1 max-w-xs">
            <template v-if="embedded">
              Ask RegIna about this warning letter.
            </template>
            <template v-else-if="effectiveMode === 'single_letter'">
              Select a warning letter above, then ask anything about it.
            </template>
            <template v-else>
              Ask questions across all FDA warning letters in the database.
            </template>
          </p>
        </div>
        <div class="flex flex-col gap-2 mt-2 w-full max-w-sm">
          <button
            v-for="suggestion in suggestions"
            :key="suggestion"
            @click="useSuggestion(suggestion)"
            class="text-left text-sm text-slate-600 bg-white border border-slate-200 rounded-xl px-4 py-2.5 hover:border-[#007aff]/40 hover:text-[#007aff] transition-all shadow-sm"
          >
            {{ suggestion }}
          </button>
        </div>
      </div>

      <!-- Message list -->
      <template v-for="msg in localMessages" :key="msg.id">
        <!-- User bubble -->
        <div class="flex justify-end">
          <div
            class="max-w-[75%] px-4 py-3 rounded-3xl rounded-tr-md text-white text-sm leading-relaxed shadow-sm"
            style="background: #007aff;"
          >
            {{ msg.question }}
          </div>
        </div>

        <!-- RegIna bubble -->
        <div class="flex gap-3 items-start">
          <div class="flex-shrink-0 h-8 w-8 rounded-xl bg-[#0f2548] flex items-center justify-center shadow">
            <span class="text-white text-xs font-bold font-serif">R</span>
          </div>
          <div class="flex-1 min-w-0">
            <div class="bg-white rounded-3xl rounded-tl-md shadow-sm border border-slate-100 px-5 py-4">
              <div
                class="prose prose-sm max-w-none text-slate-800 leading-relaxed"
                v-html="renderMarkdown(msg.answer)"
              ></div>
            </div>

            <!-- Sources (collapsible) -->
            <div v-if="msg.sources && msg.sources.length > 0" class="mt-2 ml-1">
              <button
                @click="toggleSources(msg.id)"
                class="flex items-center gap-1.5 text-xs text-slate-400 hover:text-slate-600 transition-colors"
              >
                <span class="material-symbols-outlined text-[14px]">
                  {{ openSources.has(msg.id) ? 'expand_less' : 'expand_more' }}
                </span>
                {{ msg.sources.length }} source{{ msg.sources.length !== 1 ? 's' : '' }}
              </button>

              <div v-if="openSources.has(msg.id)" class="mt-2 space-y-1.5">
                <div
                  v-for="(source, idx) in msg.sources"
                  :key="idx"
                  class="flex items-start gap-2 bg-white rounded-xl border border-slate-100 px-3 py-2.5 shadow-sm"
                >
                  <span class="flex-shrink-0 h-5 w-5 rounded-full bg-slate-100 text-slate-500 text-[10px] font-bold flex items-center justify-center mt-0.5">
                    {{ idx + 1 }}
                  </span>
                  <div class="min-w-0 flex-1">
                    <p class="text-xs font-medium text-slate-700 truncate">
                      {{ source.company_name || source.warning_letter_url_id || 'FDA Warning Letter' }}
                    </p>
                    <p v-if="source.chunk_text" class="text-xs text-slate-400 mt-0.5 line-clamp-2">
                      {{ source.chunk_text }}
                    </p>
                    <div class="flex items-center gap-3 mt-1">
                      <span v-if="source.issue_date || source.posted_date" class="text-[11px] text-slate-400">
                        {{ formatDate(source.issue_date || source.posted_date) }}
                      </span>
                      <span v-if="source.similarity_score" class="text-[11px] text-slate-400">
                        {{ Math.round(source.similarity_score * 100) }}% match
                      </span>
                    </div>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </template>

      <!-- Loading indicator -->
      <div v-if="loading" class="flex gap-3 items-start">
        <div class="flex-shrink-0 h-8 w-8 rounded-xl bg-[#0f2548] flex items-center justify-center shadow">
          <span class="text-white text-xs font-bold font-serif">R</span>
        </div>
        <div class="bg-white rounded-3xl rounded-tl-md shadow-sm border border-slate-100 px-5 py-4">
          <div class="flex items-center gap-1.5">
            <span class="h-2 w-2 rounded-full bg-slate-300 animate-bounce" style="animation-delay: 0ms"></span>
            <span class="h-2 w-2 rounded-full bg-slate-300 animate-bounce" style="animation-delay: 150ms"></span>
            <span class="h-2 w-2 rounded-full bg-slate-300 animate-bounce" style="animation-delay: 300ms"></span>
          </div>
        </div>
      </div>

      <!-- Error -->
      <div v-if="localError" class="flex justify-center">
        <div class="flex items-center gap-2 text-sm text-red-600 bg-red-50 border border-red-100 rounded-xl px-4 py-2.5">
          <span class="material-symbols-outlined text-[16px]">error</span>
          {{ localError }}
        </div>
      </div>

      <div ref="scrollAnchor"></div>
    </div>

    <!-- Input Bar -->
    <div class="flex-shrink-0 bg-white border-t border-slate-200 px-4 py-3">
      <div class="max-w-3xl mx-auto">
        <form @submit.prevent="handleSend" class="flex items-end gap-2">
          <div
            class="flex-1 flex items-end gap-2 bg-slate-50 border border-slate-200 rounded-2xl px-4 py-3 focus-within:border-[#007aff] focus-within:ring-2 focus-within:ring-[#007aff]/20 transition-all"
          >
            <textarea
              ref="inputEl"
              v-model="inputText"
              @keydown.enter.exact.prevent="handleSend"
              @input="autoResize"
              rows="1"
              placeholder="Ask RegIna…"
              class="flex-1 bg-transparent resize-none text-sm text-slate-800 placeholder-slate-400 focus:outline-none leading-relaxed max-h-32"
              :disabled="loading || (!embedded && effectiveMode === 'single_letter' && !hasLetter)"
            ></textarea>
          </div>
          <button
            type="submit"
            :disabled="!canSend"
            class="flex-shrink-0 h-10 w-10 rounded-full flex items-center justify-center transition-all"
            :class="canSend
              ? 'bg-[#007aff] hover:bg-[#0070e0] text-white shadow-md hover:shadow-lg active:scale-95'
              : 'bg-slate-200 text-slate-400 cursor-not-allowed'"
          >
            <span class="material-symbols-outlined text-[18px]">arrow_upward</span>
          </button>
        </form>
        <p class="text-center text-[11px] text-slate-400 mt-2">
          RegIna can make mistakes. Verify critical information.
        </p>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, watch, nextTick } from 'vue'
import { marked } from 'marked'
import { useChatStore } from '../../stores/chatStore'
import { useApi } from '../../composables/useApi'

const props = defineProps({
  letterId: { type: String, default: null },
  embedded: { type: Boolean, default: false }
})

const chatStore = useChatStore()
const { sendChatQuery } = useApi()

// Template refs
const messagesEl = ref(null)
const scrollAnchor = ref(null)
const inputEl = ref(null)

// Local state
const inputText = ref('')
const openSources = ref(new Set())
const loading = ref(false)
const localError = ref(null)

// When embedded with a letterId, use per-letter conversations from the store
const effectiveMode = computed(() => props.embedded && props.letterId ? 'single_letter' : chatStore.mode)
const hasLetter = computed(() => !!chatStore.selectedLetter)

const localMessages = computed(() => {
  if (props.embedded && props.letterId) {
    return chatStore.getMessagesForLetter(props.letterId)
  }
  return chatStore.messages
})

const canSend = computed(() => {
  if (loading.value || !inputText.value.trim()) return false
  if (props.embedded) return true // letterId is always set
  if (effectiveMode.value === 'single_letter' && !chatStore.selectedLetter) return false
  return true
})

const suggestions = computed(() => {
  if (effectiveMode.value === 'single_letter') {
    return [
      'What are the main violations cited in this letter?',
      'What corrective actions does the FDA require?',
      'What CFR regulations are referenced?',
    ]
  }
  return [
    'Which companies received the most warning letters?',
    'What are the most common FDA violation types?',
    'Summarize recent warning letters about sterility failures.',
  ]
})

// Methods
function renderMarkdown(text) {
  if (!text) return ''
  return marked.parse(text, { breaks: true })
}

function formatDate(dateStr) {
  if (!dateStr) return ''
  try {
    return new Date(dateStr).toLocaleDateString('en-US', { year: 'numeric', month: 'short', day: 'numeric' })
  } catch {
    return dateStr
  }
}

function toggleSources(msgId) {
  const next = new Set(openSources.value)
  if (next.has(msgId)) {
    next.delete(msgId)
  } else {
    next.add(msgId)
  }
  openSources.value = next
}

function autoResize() {
  const el = inputEl.value
  if (!el) return
  el.style.height = 'auto'
  el.style.height = Math.min(el.scrollHeight, 128) + 'px'
}

async function handleSend() {
  if (!canSend.value) return
  const question = inputText.value.trim()
  inputText.value = ''
  await nextTick()
  if (inputEl.value) inputEl.value.style.height = 'auto'

  loading.value = true
  localError.value = null

  try {
    const letterId = props.embedded ? props.letterId : chatStore.selectedLetter?.warning_letter_url_id
    const mode = effectiveMode.value

    // Build conversation history from local messages
    const history = localMessages.value.map(msg => ({
      question: msg.question,
      answer: msg.answer
    }))

    const response = await sendChatQuery(question, mode, letterId, history)

    if (props.embedded && props.letterId) {
      chatStore.addMessageForLetter(props.letterId, question, response.answer, response.sources)
    } else {
      chatStore.addMessage(question, response.answer, response.sources)
    }
  } catch (err) {
    localError.value = err.message
    console.error('Chat error:', err)
  } finally {
    loading.value = false
  }
}

function useSuggestion(text) {
  inputText.value = text
  nextTick(() => inputEl.value?.focus())
}

function scrollToBottom() {
  nextTick(() => {
    // Jump scroll instantly to avoid animated layout shifting.
    // We prefer controlling the scroll container directly.
    const el = messagesEl.value
    if (el) {
      el.scrollTop = el.scrollHeight
      return
    }
    // Fallback for cases where the ref isn't ready yet.
    scrollAnchor.value?.scrollIntoView({ behavior: 'auto', block: 'end' })
  })
}

// Auto-scroll when messages change
watch(() => localMessages.value.length, scrollToBottom)
</script>

<style scoped>
:deep(.prose p) { margin: 0 0 0.5rem; }
:deep(.prose p:last-child) { margin-bottom: 0; }
:deep(.prose ul) { margin: 0.5rem 0; padding-left: 1.25rem; list-style: disc; }
:deep(.prose ol) { margin: 0.5rem 0; padding-left: 1.25rem; list-style: decimal; }
:deep(.prose li) { margin: 0.15rem 0; }
:deep(.prose strong) { font-weight: 600; color: #1e293b; }
:deep(.prose code) {
  font-family: 'Roboto Mono', monospace;
  font-size: 0.8em;
  background: #f1f5f9;
  padding: 0.1em 0.35em;
  border-radius: 4px;
  color: #0f2548;
}
:deep(.prose h1, .prose h2, .prose h3) {
  font-family: 'Merriweather', serif;
  font-weight: 700;
  color: #0f172a;
  margin: 0.75rem 0 0.35rem;
}

.line-clamp-2 {
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
</style>
