import axios from 'axios'

// API base URL - configure via environment variable
const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || '/api'

// Axios timeout in ms (useful because full-letter context stuffing can be slow).
// Defaults to 120s for local dev; override with VITE_API_TIMEOUT_MS.
const parsedTimeoutMs = Number(import.meta.env.VITE_API_TIMEOUT_MS)
const API_TIMEOUT_MS = Number.isFinite(parsedTimeoutMs) && parsedTimeoutMs > 0 ? parsedTimeoutMs : 120000

const api = axios.create({
  baseURL: API_BASE_URL,
  timeout: API_TIMEOUT_MS,
  headers: {
    'Content-Type': 'application/json'
  }
})

export function useApi() {
  /**
   * Fetch available warning letters (paginated)
   * @param {Object} params - { page_size, next_token }
   */
  async function fetchLetters(params = {}) {
    try {
      const response = await api.get('/letters', { params })
      return response.data
    } catch (error) {
      console.error('Error fetching letters:', error)
      throw new Error(error.response?.data?.error || 'Failed to fetch letters')
    }
  }

  /**
   * Dashboard: list letters (paginated, filterable)
   * @param {Object} params - { page_size, next_token, company_name, issuing_office, date_from, date_to }
   */
  async function fetchLettersList(params = {}) {
    try {
      const response = await api.get('/api/letters', { params })
      return response.data
    } catch (error) {
      console.error('Error fetching letters list:', error)
      throw new Error(error.response?.data?.error || 'Failed to fetch letters')
    }
  }

  /**
   * Dashboard: analytics summary (total, by company, by office)
   */
  async function fetchAnalyticsSummary() {
    try {
      const response = await api.get('/api/analytics/summary')
      return response.data
    } catch (error) {
      console.error('Error fetching analytics summary:', error)
      throw new Error(error.response?.data?.error || 'Failed to fetch summary')
    }
  }

  /**
   * Analytics: extended chart-friendly aggregates
   * @param {Object} params - { date_from, date_to, interval }
   */
  async function fetchAnalyticsExtended(params = {}) {
    try {
      const response = await api.get('/api/analytics/extended', { params })
      return response.data
    } catch (error) {
      console.error('Error fetching extended analytics:', error)
      throw new Error(error.response?.data?.error || 'Failed to fetch extended analytics')
    }
  }

  /**
   * Dashboard: full detail for one letter by id
   */
  async function fetchLetterDetail(id) {
    try {
      const response = await api.get(`/api/letters/${encodeURIComponent(id)}`)
      return response.data
    } catch (error) {
      console.error('Error fetching letter detail:', error)
      if (error.response?.status === 404) throw new Error('Letter not found')
      throw new Error(error.response?.data?.error || 'Failed to fetch letter')
    }
  }

  /**
   * Send chat query
   */
  async function sendChatQuery(question, mode, warningLetterId = null, conversationHistory = []) {
    try {
      const payload = {
        question,
        warning_letter_url_id: warningLetterId,
        conversation_history: conversationHistory
      }

      const response = await api.post('/chat', payload)
      return response.data
    } catch (error) {
      console.error('Error sending chat query:', error)
      throw new Error(error.response?.data?.error || 'Failed to get response')
    }
  }

  return {
    fetchLetters,
    fetchLettersList,
    fetchAnalyticsSummary,
    fetchAnalyticsExtended,
    fetchLetterDetail,
    sendChatQuery
  }
}
