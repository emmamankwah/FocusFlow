import { apiPost } from '@/lib/api'

// Older messages are dropped so the request stays small and within backend limits.
const MAX_HISTORY = 20
const MAX_CONTENT = 4000

// The UI stores { role: 'user' | 'ai', text }; the API expects
// { role: 'user' | 'assistant', content }.
export function toApiMessages(messages) {
  return messages
    .filter(
      (message) =>
        !message.error &&
        typeof message.text === 'string' &&
        message.text.trim(),
    )
    .slice(-MAX_HISTORY)
    .map((message) => ({
      role: message.role === 'ai' ? 'assistant' : 'user',
      content: message.text.trim().slice(0, MAX_CONTENT),
    }))
}

// Planner context is built authoritatively server-side from the authenticated
// user's persisted tasks, schedule, and deadline risks.
export async function sendPlannerMessage(messages) {
  const data = await apiPost('/ai/chat', {
    messages: toApiMessages(messages),
  })

  const reply = typeof data?.reply === 'string' ? data.reply.trim() : ''
  if (!reply) throw new Error('The assistant returned an empty reply.')
  return reply
}
