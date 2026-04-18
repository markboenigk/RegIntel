# FDA Warning Letters RAG Chatbot Frontend

Vue.js 3 frontend for the FDA Warning Letters RAG chatbot.

## Overview

**Framework**: Vue 3 (Composition API) + Vite
**State Management**: Pinia
**Routing**: Vue Router
**HTTP Client**: Axios
**Markdown**: Marked

## Features

- **Two query modes**:
  - Single Letter Q&A - Deep dive into specific warning letters
  - All Letters Q&A - Cross-letter pattern analysis
- **Letter selector** - Browse and select warning letters
- **Real-time chat** - Interactive Q&A with streaming responses
- **Source citations** - Displays relevant chunks with similarity scores
- **Markdown rendering** - Rich text formatting in responses
- **Responsive design** - Works on desktop and mobile

## Project Structure

```
frontend/
├── src/
│   ├── App.vue                 # Root component
│   ├── main.js                 # App entry point
│   ├── router/
│   │   └── index.js            # Route definitions
│   ├── stores/
│   │   └── chatStore.js        # Pinia state management
│   ├── composables/
│   │   ├── useChat.js          # Chat logic
│   │   └── useApi.js           # API client
│   ├── components/
│   │   ├── chat/
│   │   │   ├── ChatHeader.vue  # Mode toggle + letter selector
│   │   │   ├── ChatContainer.vue
│   │   │   ├── ChatMessage.vue
│   │   │   └── ChatInput.vue
│   │   └── letters/
│   │       └── LetterSelector.vue
│   └── views/
│       └── ChatView.vue        # Main chat view
├── package.json
├── vite.config.js
└── index.html
```

## Setup

### Prerequisites

- Node.js 18+ and npm

### Installation

```bash
cd frontend

# Install dependencies
npm install
```

### Environment Configuration

Create `.env.local` file:

```bash
# API Gateway URL (replace with your actual URL)
VITE_API_BASE_URL=https://your-api-id.execute-api.us-east-1.amazonaws.com/prod
```

## Development

### Run Development Server

```bash
npm run dev
```

Access at: http://localhost:3000

### Build for Production

```bash
npm run build
```

Output directory: `dist/`

### Preview Production Build

```bash
npm run preview
```

## Architecture

### State Management (Pinia)

**chatStore.js** manages:
- Messages array (question/answer pairs)
- Mode selection (single_letter or all_letters)
- Selected letter
- Loading state
- Error state

### Composables

**useChat.js** - Chat operations:
- `sendMessage(question)` - Send chat query
- `changeMode(mode)` - Switch between modes
- `selectLetter(letter)` - Select warning letter
- `clearConversation()` - Reset chat

**useApi.js** - API client:
- `fetchLetters()` - Get available letters
- `sendChatQuery(...)` - Send chat request

### Components

**ChatHeader.vue**:
- Mode toggle buttons
- Letter selector (conditional)

**ChatContainer.vue**:
- Displays message history
- Auto-scrolls to new messages
- Shows loading/error states

**ChatMessage.vue**:
- Renders question bubble
- Renders answer with markdown
- Displays source citations

**ChatInput.vue**:
- Text input field
- Send button
- Disabled when loading or no letter selected

**LetterSelector.vue**:
- Dropdown with warning letters
- Fetches from /letters endpoint
- Formats dates nicely

## API Integration

### GET /letters

Fetches available warning letters:

```javascript
{
  letters: [
    {
      warning_letter_url_id: "tower-laboratories-12232025",
      company_name: "Tower Laboratories, Ltd.",
      letter_date: "2025-12-23",
      posted_date: "2026-01-15",
      subject: "Warning Letter Subject"
    }
  ],
  count: 42
}
```

### POST /chat

Sends chat query:

```javascript
// Request
{
  question: "What violations were found?",
  mode: "single_letter",
  warning_letter_url_id: "tower-laboratories-12232025",
  conversation_history: []
}

// Response
{
  answer: "The warning letter identified...",
  sources: [
    {
      id: "tower-laboratories-12232025_violation_1",
      score: 0.92,
      company_name: "Tower Laboratories, Ltd.",
      letter_date: "2025-12-23",
      violation_number: "1",
      section_title: "Inadequate cleaning validation"
    }
  ],
  mode: "single_letter",
  chunks_retrieved: 5
}
```

## Deployment

### S3 + CloudFront

```bash
# Build
npm run build

# Upload to S3
aws s3 sync dist/ s3://your-frontend-bucket/ --delete

# Invalidate CloudFront cache
aws cloudfront create-invalidation \
  --distribution-id YOUR_DISTRIBUTION_ID \
  --paths "/*"
```

### Environment Variables for Production

Set in CloudFront environment or build time:

```bash
VITE_API_BASE_URL=https://api.regintel.com/prod
```

## Styling

**Design System**:
- Primary color: #3498db (blue)
- Secondary color: #2c3e50 (dark blue-gray)
- Success color: #27ae60 (green)
- Error color: #e74c3c (red)
- Background: #f8f9fa (light gray)

**Typography**:
- Font family: System fonts (-apple-system, Roboto, etc.)
- Base font size: 16px
- Line height: 1.6

## Browser Support

- Chrome/Edge 90+
- Firefox 88+
- Safari 14+

## Troubleshooting

### API calls failing

**Symptom**: Network errors or CORS errors

**Solution**:
1. Check VITE_API_BASE_URL is correct
2. Verify API Gateway has CORS enabled
3. Check browser console for error details

### Letter selector empty

**Symptom**: No letters in dropdown

**Solution**:
1. Verify `/letters` endpoint returns data
2. Check DynamoDB has records with status `embeddings_stored`
3. Check browser network tab for API response

### Build errors

**Symptom**: `npm run build` fails

**Solution**:
1. Delete `node_modules` and run `npm install` again
2. Check Node.js version (requires 18+)
3. Clear Vite cache: `rm -rf node_modules/.vite`

## Future Enhancements

- [ ] Add conversation export (PDF/JSON)
- [ ] Implement message editing/retry
- [ ] Add keyboard shortcuts
- [ ] Save conversation history to localStorage
- [ ] Add dark mode
- [ ] Implement voice input
- [ ] Add file upload for custom documents
- [ ] Multi-language support

## License

Private - Internal use only
