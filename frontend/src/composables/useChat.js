import { useChatStore } from '../stores/chatStore'
import { useApi } from './useApi'

export function useChat() {
  const chatStore = useChatStore()
  const { sendChatQuery } = useApi()

  /**
   * Send a chat message
   */
  async function sendMessage(question) {
    if (!question.trim()) {
      return
    }

    chatStore.setLoading(true)
    chatStore.setError(null)

    try {
      const response = await sendChatQuery(
        question,
        chatStore.mode,
        chatStore.selectedLetter?.warning_letter_url_id,
        chatStore.conversationHistory
      )

      chatStore.addMessage(question, response.answer, response.sources)
    } catch (error) {
      chatStore.setError(error.message)
      console.error('Chat error:', error)
    } finally {
      chatStore.setLoading(false)
    }
  }

  /**
   * Change chat mode
   */
  function changeMode(newMode) {
    chatStore.setMode(newMode)
  }

  /**
   * Select a warning letter
   */
  function selectLetter(letter) {
    chatStore.setSelectedLetter(letter)
  }

  /**
   * Clear conversation
   */
  function clearConversation() {
    chatStore.clearMessages()
  }

  return {
    sendMessage,
    changeMode,
    selectLetter,
    clearConversation
  }
}
