import { useEffect, useState } from 'react'

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000'

const examplePrompts = [
  'Find something spicy under ₹300',
  'Show me a Jain lunch',
  'I want a vegetarian dinner without dairy',
]

function App() {
  const [message, setMessage] = useState('')
  const [health, setHealth] = useState({ state: 'checking', service: '' })

  useEffect(() => {
    const controller = new AbortController()

    fetch(`${API_BASE_URL}/health`, { signal: controller.signal })
      .then((response) => {
        if (!response.ok) {
          throw new Error(`Health check failed with HTTP ${response.status}`)
        }
        return response.json()
      })
      .then((data) => {
        setHealth({ state: data.status === 'ok' ? 'connected' : 'error', service: data.service || '' })
      })
      .catch((error) => {
        if (error.name !== 'AbortError') {
          setHealth({ state: 'offline', service: '' })
        }
      })

    return () => controller.abort()
  }, [])

  return (
    <main className="shell">
      <section className="hero">
        <p className="eyebrow">TWIGGY GENIE</p>
        <h1>Food that understands you.</h1>
        <p className="intro">
          Tell Genie what you want. It will respect your diet, allergies, budget,
          and delivery time before showing you a cart preview.
        </p>
        <div className={`health-pill ${health.state}`} role="status" aria-live="polite">
          <span className="health-dot" />
          {health.state === 'checking' && 'Checking Commerce API...'}
          {health.state === 'connected' && `Commerce API connected${health.service ? ` · ${health.service}` : ''}`}
          {health.state === 'offline' && 'Commerce API unavailable'}
          {health.state === 'error' && 'Commerce API returned an error'}
        </div>
      </section>

      <section className="chat-card" aria-label="Genie chat preview">
        <div className="message genie-message">
          <span className="avatar">G</span>
          <div>
            <p className="message-label">Genie</p>
            <p>Hi! What would you like to order today?</p>
          </div>
        </div>

        <div className="prompt-list" aria-label="Example requests">
          {examplePrompts.map((prompt) => (
            <button key={prompt} type="button" onClick={() => setMessage(prompt)}>
              {prompt}
            </button>
          ))}
        </div>

        <form className="composer" onSubmit={(event) => event.preventDefault()}>
          <input
            value={message}
            onChange={(event) => setMessage(event.target.value)}
            placeholder="Ask for a meal..."
            aria-label="Message Genie"
          />
          <button type="submit">Send</button>
        </form>
      </section>

      <p className="setup-note">Frontend foundation is ready. Commerce and MCP connections come next.</p>
    </main>
  )
}

export default App
