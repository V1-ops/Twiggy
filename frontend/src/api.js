const base = (import.meta.env.VITE_API_BASE_URL || location.origin).replace(/\/$/, '')

function logFailure(method, path, stage, response) {
  const status = response?.status
  const header = response?.headers.get('X-Request-ID') || ''
  const requestId = /^[0-9a-f]{32}$/.test(header) ? header : undefined
  const route = path.split('?')[0].replace(/\/[0-9a-f-]{36}(?=\/|$)/gi, '/:id')
  const level = (status >= 400 && status < 500) || stage === 'chat_rejected' ? 'warn' : 'error'
  console[level]('[Twiggy api.js] Request failed', { method, route, stage, status, requestId })
}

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
    logFailure(method, path, 'network')
    throw new ApiError('Could not connect to Twiggy. Try again when the connection is back.', 0)
  }
  if (!response.ok) {
    logFailure(method, path, 'http', response)
    const error = await response.json().catch(() => ({}))
    const detail = Array.isArray(error.detail) ? error.detail[0]?.msg : error.detail
    throw new ApiError(error.error?.message || (typeof detail === 'string' && detail) || 'Something went wrong. Please try again.', response.status, error.error?.code)
  }
  return response
}

export async function api(path, options) {
  const response = await request(path, options)
  try {
    return await response.json()
  } catch (error) {
    if (error.name !== 'AbortError') logFailure(options?.method || 'GET', path, 'json_decode', response)
    throw error
  }
}

export async function chatStream(token, message, conversationId, onTool) {
  const path = '/chat/stream'
  const response = await request(path, {
    token, method: 'POST', body: { message, conversation_id: conversationId },
  })
  let reader
  let stage = 'stream_open'
  let buffer = ''
  try {
    reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
    for (;;) {
      stage = 'stream_read'
      const { value, done } = await reader.read()
      if (done) break
      buffer += value
      let boundary
      while ((boundary = buffer.indexOf('\n\n')) !== -1) {
        const frame = buffer.slice(0, boundary)
        buffer = buffer.slice(boundary + 2)
        if (!frame.startsWith('data: ')) continue
        stage = 'stream_decode'
        const event = JSON.parse(frame.slice(6))
        if (event.type === 'tool') {
          stage = 'tool_callback'
          onTool(event.name)
        }
        if (event.type === 'reply') {
          if (['error', 'blocked'].includes(event.reply.status)) logFailure('POST', path, 'chat_rejected', response)
          return event.reply
        }
        if (event.type === 'error') {
          stage = 'stream_server_error'
          throw new Error(event.message)
        }
      }
    }
    stage = 'stream_incomplete'
    throw new Error('The reply was interrupted. Check your cart or orders before trying again.')
  } catch (error) {
    logFailure('POST', path, stage, response)
    throw error
  } finally {
    if (reader) {
      await reader.cancel().catch(() => {})
      reader.releaseLock()
    }
  }
}
