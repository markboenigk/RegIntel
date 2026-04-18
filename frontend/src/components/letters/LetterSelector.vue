<template>
  <div class="letter-selector">
    <select
      v-model="selectedLetterId"
      @change="handleSelectLetter"
      class="letter-select"
    >
      <option value="">Select a warning letter...</option>
      <option
        v-for="letter in letters"
        :key="letter.warning_letter_url_id"
        :value="letter.warning_letter_url_id"
      >
        {{ letter.company_name }} - {{ formatDate(letter.letter_date) }}
      </option>
    </select>

    <div v-if="loading" class="loading">Loading letters...</div>
    <div v-if="error" class="error">{{ error }}</div>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { useApi } from '../../composables/useApi'
import { useChat } from '../../composables/useChat'

const { fetchLetters } = useApi()
const { selectLetter } = useChat()

const letters = ref([])
const selectedLetterId = ref('')
const loading = ref(false)
const error = ref(null)

onMounted(async () => {
  loading.value = true
  try {
    const data = await fetchLetters()
    letters.value = data.letters || []
  } catch (err) {
    error.value = 'Failed to load letters'
    console.error(err)
  } finally {
    loading.value = false
  }
})

function handleSelectLetter() {
  const letter = letters.value.find(l => l.warning_letter_url_id === selectedLetterId.value)
  if (letter) {
    selectLetter(letter)
  }
}

function formatDate(dateStr) {
  if (!dateStr) return 'Unknown date'
  const date = new Date(dateStr)
  return date.toLocaleDateString('en-US', { year: 'numeric', month: 'short', day: 'numeric' })
}
</script>

<style scoped>
.letter-selector {
  flex: 1;
  max-width: 500px;
}

.letter-select {
  width: 100%;
  padding: 0.5rem;
  background-color: white;
  color: #2c3e50;
  border: 1px solid #bdc3c7;
  border-radius: 0.375rem;
  font-size: 0.875rem;
  cursor: pointer;
}

.letter-select:focus {
  outline: none;
  border-color: #3498db;
}

.loading,
.error {
  margin-top: 0.5rem;
  font-size: 0.75rem;
}

.error {
  color: #e74c3c;
}

.loading {
  color: #95a5a6;
}
</style>
