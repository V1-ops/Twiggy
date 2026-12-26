import { useCallback, useEffect, useRef, useState } from 'react'
import { api, chatStream } from './api'
import { Orders, Profile, SignIn } from './account'
import { Brand, Cart, Chat, Dialog, Review, money } from './ordering'

const sessionKey = 'twiggy-session'
const approval = status => ['awaiting_approval', 'awaiting_extra_approval'].includes(status)

function Kitchen({ token, endSession }) {
  const [profile, setProfile] = useState(null)
  const [data, setData] = useState(null)
  const [messages, setMessages] = useState([])
  const [tools, setTools] = useState([])
  const [busy, setBusy] = useState(false)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [dialog, setDialog] = useState(null)
  const [review, setReview] = useState(null)
  const [selected, setSelected] = useState(null)
  const conversation = useRef(null)
  const submitting = useRef(false)
  const mobileCart = useRef(false)
  const request = useCallback(async (path, options = {}) => {
    try {
      return await api(path, { ...options, token })
    } catch (error) {
      if (error.status === 401) endSession('Your session expired. Sign in again to continue.')
      throw error
    }
  }, [token, endSession])

  const load = useCallback(async signal => {
    setLoading(true)
    setError('')
    try {
      const [account, cart] = await Promise.all([request('/profile', { signal }), request('/cart', { signal })])
      if (signal?.aborted) return
      setData(cart)
      setProfile(account)
      if (!account.city) setDialog('profile')
    } catch (error) {
      if (!signal?.aborted) setError(error.message)
    } finally {
      if (!signal?.aborted) setLoading(false)
    }
  }, [request])

  useEffect(() => {
    const controller = new AbortController()
    load(controller.signal)
    return () => controller.abort()
  }, [load])

  const address = profile?.addresses.find(item => item.id === profile.default_address_id)
  const canDeliver = address?.latitude != null && address?.longitude != null
  function reset() {
    conversation.current = null
    setMessages([])
    setReview(null)
    setError('')
  }

  async function send(message, label) {
    if (submitting.current || !message.trim()) return
    submitting.current = true
    setBusy(true)
    setTools([])
    setError('')
    setMessages(items => [...items, { user: label || message }])
    try {
      const reply = await chatStream(token, message, conversation.current, name => setTools(items => [...items, name]))
      conversation.current = reply.conversation_id
      setMessages(items => [...items, reply])
      if (reply.cart) setData({ cart: reply.cart })
      if (approval(reply.status)) {
        setReview(reply)
        setDialog('review')
      } else {
        setReview(null)
        setDialog(reply.order && reply.status === 'placed' ? 'orders' : dialog === 'cart' ? 'cart' : null)
        if (reply.order && reply.status === 'placed') setSelected(reply.order.order_id)
        if (reply.status === 'error' || reply.status === 'blocked') setError(reply.message)
        if (reply.error_code === 'LOCATION_REQUIRED' || reply.error_code === 'CITY_REQUIRED') setDialog('profile')
        if (reply.tools.some(name => ['add_to_cart', 'place_order', 'preview_order'].includes(name))) {
          try { setData(await request('/cart')) }
          catch (error) { setError(error.message) }
        }
      }
    } catch (error) {
      if (error.status === 401) endSession('Your session expired. Sign in again to continue.')
      if (error.status === 404) conversation.current = null
      setError(error.message)
      setReview(null)
      setDialog(null)
      // Refresh totals if the network broke during a cart update or checkout.
      if (!error.status) {
        try { setData(await request('/cart')) } catch { /* Keep the connection message. */ }
      }
    } finally {
      submitting.current = false
      setBusy(false)
    }
  }

  async function profileChanged(next) {
    setProfile(next)
    conversation.current = null
    setMessages([])
    setReview(null)
    try { setData(await request('/cart')) }
    catch (error) { setError(error.message) }
  }

  const checkout = () => {
    if (!canDeliver) {
      setDialog('profile')
      return
    }
    mobileCart.current = dialog === 'cart'
    send('checkout', 'Review my order')
  }
  const change = (dish, quantity) => send(
    quantity ? 'set ' + dish.dish_id + ' to ' + quantity : 'remove ' + dish.dish_id,
    quantity ? 'Set ' + dish.name + ' to ' + quantity : 'Remove ' + dish.name,
  )
  const cartProps = { data, disabled: busy, change, review: checkout }

  return <>
    <header className="navbar">
      <div className="nav-inner">
        <Brand />
        {profile && <button className="location text-button" onClick={() => setDialog('profile')} disabled={busy}>
          <span aria-hidden="true">⌖</span><span>{address?.label || 'Delivery address'}</span><span className="nav-city">{address?.city || profile.city || ''}</span>
        </button>}
        <div className="nav-actions">
          <button className="secondary compact" onClick={() => { setSelected(null); setDialog('orders') }} disabled={busy || !profile}>My orders</button>
          {profile ? <button className="account" aria-label="Your profile" onClick={() => setDialog('profile')} disabled={busy}>{profile.email.charAt(0).toUpperCase()}</button> :
            <button className="text-button" onClick={() => endSession()}>Sign out</button>}
        </div>
      </div>
    </header>
    <main className="app">
      {error && <div className="notice warning line" role="alert"><span>{error}</span><button className="text-button" onClick={() => setError('')} aria-label="Dismiss error">×</button></div>}
      {loading && <p role="status" className="notice">Loading your kitchen…</p>}
      {!loading && !profile && <button className="primary" onClick={() => load()}>Retry connection</button>}
      {profile && <>
        {!canDeliver && <div className="line notice setup"><span>Add a delivery address for ETA and checkout.</span><button className="text-button" disabled={busy} onClick={() => setDialog('profile')}>Add address</button></div>}
        <div className="workspace">
          <Chat messages={messages} busy={busy} tools={tools} onSend={send} reset={reset} />
          <aside className="desktop-cart"><Cart {...cartProps} /></aside>
        </div>
        <nav className="mobile-dock" aria-label="Cart">
          <button className="primary full" disabled={busy} onClick={() => setDialog('cart')}>View cart · {money(data?.cart.total_paise || 0)} <span aria-hidden="true">↑</span></button>
        </nav>
      </>}
    </main>
    {dialog === 'cart' && <Dialog title="Shopping cart" busy={busy} onClose={() => setDialog(null)}>
      {error && <p className="notice warning" role="alert">{error}</p>}
      <Cart {...cartProps} />
    </Dialog>}
    {dialog === 'profile' && profile && <Profile profile={profile} request={request} onChange={profileChanged} close={() => setDialog(null)} signOut={() => endSession()} />}
    {dialog === 'review' && review && <Review review={review} address={address} sending={busy} approve={send} close={async () => {
      await send('no', 'Back to cart')
      if (mobileCart.current) setDialog('cart')
    }} />}
    {dialog === 'orders' && <Orders request={request} selected={selected} onSelect={setSelected} close={() => setDialog(null)} />}
  </>
}

export default function App() {
  const [token, setToken] = useState(() => sessionStorage.getItem(sessionKey))
  const [notice, setNotice] = useState('')
  const endSession = useCallback((message = '') => {
    sessionStorage.removeItem(sessionKey)
    setNotice(message)
    setToken(null)
  }, [])
  return token ? <Kitchen key={token} token={token} endSession={endSession} /> : <SignIn notice={notice} onSignIn={value => {
    sessionStorage.setItem(sessionKey, value)
    setNotice('')
    setToken(value)
  }} />
}
