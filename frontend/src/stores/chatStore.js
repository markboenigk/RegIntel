import { defineStore } from 'pinia'
import { ref, computed } from 'vue'

export const useChatStore = defineStore('chat', () => {
  // State
  const messages = ref([])
  const mode = ref('single_letter') // 'single_letter' or 'all_letters'
  const selectedLetter = ref(null)
  const isLoading = ref(false)
  const error = ref(null)

  // Per-letter conversation map for embedded chat panels
  const letterConversations = ref({})

  // Letter pagination state
  const letters = ref([])
  const nextToken = ref(null)
  const hasMoreLetters = ref(true)
  const lettersLoading = ref(false)
  const lettersError = ref(null)

  // Letter search state
  const searchQuery = ref('')
  const isSearching = ref(false)

  // Getters
  const conversationHistory = computed(() => {
    return messages.value.map(msg => ({
      question: msg.question,
      answer: msg.answer
    }))
  })

  // Actions
  function setMode(newMode) {
    mode.value = newMode
    // Clear messages when switching modes
    messages.value = []
  }

  function setSelectedLetter(letter) {
    selectedLetter.value = letter
    // Clear messages when switching letters
    messages.value = []
  }

  function addMessage(question, answer, sources = []) {
    messages.value.push({
      id: Date.now(),
      question,
      answer,
      sources,
      timestamp: new Date().toISOString()
    })
  }

  function clearMessages() {
    messages.value = []
  }

  function setLoading(loading) {
    isLoading.value = loading
  }

  function setError(err) {
    error.value = err
  }

  // Letter pagination actions
  function setLetters(letterList, token = null) {
    letters.value = letterList
    nextToken.value = token
    hasMoreLetters.value = token !== null
  }

  function appendLetters(letterList, token = null) {
    // Deduplicate by warning_letter_url_id before appending
    const existingIds = new Set(letters.value.map(l => l.warning_letter_url_id))
    const newLetters = letterList.filter(l => !existingIds.has(l.warning_letter_url_id))
    letters.value = [...letters.value, ...newLetters]
    nextToken.value = token
    hasMoreLetters.value = token !== null
  }

  function setLettersLoading(loading) {
    lettersLoading.value = loading
  }

  function setLettersError(err) {
    lettersError.value = err
  }

  function clearLetters() {
    letters.value = []
    nextToken.value = null
    hasMoreLetters.value = true
    lettersError.value = null
  }

  function setSearchQuery(query) {
    searchQuery.value = query
  }

  function setIsSearching(searching) {
    isSearching.value = searching
  }

  function resetLetterSearch() {
    searchQuery.value = ''
    isSearching.value = false
    clearLetters()
  }

  // Per-letter conversation helpers (for embedded ChatPanel)
  function getMessagesForLetter(letterId) {
    return letterConversations.value[letterId] || []
  }

  function addMessageForLetter(letterId, question, answer, sources = []) {
    if (!letterConversations.value[letterId]) {
      letterConversations.value[letterId] = []
    }
    letterConversations.value[letterId].push({
      id: Date.now(),
      question,
      answer,
      sources,
      timestamp: new Date().toISOString()
    })
  }

  function clearConversationForLetter(letterId) {
    delete letterConversations.value[letterId]
  }

  return {
    // State
    messages,
    mode,
    selectedLetter,
    isLoading,
    error,
    letterConversations,
    letters,
    nextToken,
    hasMoreLetters,
    lettersLoading,
    lettersError,
    searchQuery,
    isSearching,

    // Getters
    conversationHistory,

    // Actions
    setMode,
    setSelectedLetter,
    addMessage,
    clearMessages,
    setLoading,
    setError,
    setLetters,
    appendLetters,
    setLettersLoading,
    setLettersError,
    clearLetters,
    setSearchQuery,
    setIsSearching,
    resetLetterSearch,
    getMessagesForLetter,
    addMessageForLetter,
    clearConversationForLetter
  }
})
