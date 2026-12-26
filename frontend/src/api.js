const base = (import.meta.env.VITE_API_BASE_URL || location.origin).replace(/\/$/, '')

export class ApiError extends Error {
  constructor(message, status, code) {
    super(message)
    this.status = status
    this.code = code
  }
}

async function request(path, { token, method = 'GET', body, signal } = {}) {
  const headers = {}
  if (token) headers.Authorization = 'Bearer ' + token
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  let response
  try {
    response = await fetch(base + '/api' + path, { method, headers, body: JSON.stringify(body), signal })
  } catch (error) {
    if (error.name === 'AbortError') throw error
    throw new ApiError('Could not connect to Twiggy. Try again when the connection is back.', 0)
  }
  if (!response.ok) {
    const error = await response.json().catch(() => ({}))
    const detail = Array.isArray(error.detail) ? error.detail[0]?.msg : error.detail
    throw new ApiError(error.error?.message || (typeof detail === 'string' && detail) || 'Something went wrong. Please try again.', response.status, error.error?.code)
  }
  return response
}

export async function api(path, options) {
  return (await request(path, options)).json()
}

export async function chatStream(token, message, conversationId, onTool) {
  const response = await request('/chat/stream', {
    token, method: 'POST', body: { message, conversation_id: conversationId },
  })
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
  let buffer = ''
  try {
    for (;;) {
      const { value, done } = await reader.read()
      if (done) break
      buffer += value
      let boundary
      while ((boundary = buffer.indexOf('\n\n')) !== -1) {
        const frame = buffer.slice(0, boundary)
        buffer = buffer.slice(boundary + 2)
        if (!frame.startsWith('data: ')) continue
        const event = JSON.parse(frame.slice(6))
        if (event.type === 'tool') onTool(event.name)
        if (event.type === 'reply') return event.reply
        if (event.type === 'error') throw new Error(event.message)
      }
    }
    throw new Error('The reply was interrupted. Check your cart or orders before trying again.')
  } finally {
    await reader.cancel().catch(() => {})
    reader.releaseLock()
  }
}
