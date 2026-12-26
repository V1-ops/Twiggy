import { useEffect, useState } from 'react'
import { api } from './api'
import { Brand, Dialog, Items, money, statusLabel, time } from './ordering'
import hero from './assets/paneer.webp'

export function SignIn({ onSignIn, notice }) {
  const [signup, setSignup] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  async function enter(path, body) {
    if (busy) return
    setError('')
    setBusy(true)
    try {
      const result = await api(path, { method: 'POST', body })
      onSignIn(result.token)
    } catch (error) {
      setError(error.message)
    } finally {
      setBusy(false)
    }
  }
  return <main className="signin">
    <div className="signin-image"><img src={hero} alt="Charred paneer tikka with fresh lime and green chutney" /></div>
    <section className="signin-panel">
      <Brand />
      <h1>{signup ? 'Create your account' : 'What’s for dinner?'}</h1>
      <p className="muted">{signup ? 'Save your preferences and delivery address.' : 'Sign in to find a meal and order with Genie.'}</p>
      <form className="form" onSubmit={event => {
        event.preventDefault()
        enter('/auth/' + (signup ? 'signup' : 'login'), Object.fromEntries(new FormData(event.currentTarget)))
      }}>
        <label>Email<input name="email" type="email" required autoComplete="email" maxLength={320} /></label>
        <label>Password<input name="password" type="password" required minLength={8} maxLength={128} autoComplete={signup ? 'new-password' : 'current-password'} /></label>
        {(error || notice) && <p className="notice warning" role="alert">{error || notice}</p>}
        <button className="primary full" disabled={busy}>{busy ? 'Please wait…' : signup ? 'Create account' : 'Sign in'}</button>
      </form>
      <div className="signin-actions">
        <button className="text-button" disabled={busy} onClick={() => { setSignup(!signup); setError('') }}>{signup ? 'Back to sign in' : 'Create an account'}</button>
        <button className="secondary" disabled={busy} onClick={() => enter('/eval/token', { city: 'Bengaluru', diet: 'veg', allergens: [], budget: 600 })}>Try a demo</button>
      </div>
    </section>
  </main>
}

export function Profile({ profile, request, onChange, close, signOut }) {
  const address = profile.addresses.find(item => item.id === profile.default_address_id)
  const [busy, setBusy] = useState(false)
  const [feedback, setFeedback] = useState(null)
  const [adding, setAdding] = useState(address?.latitude == null || address?.longitude == null)
  const [coords, setCoords] = useState({ latitude: '', longitude: '' })

  async function save(operation, message) {
    setBusy(true)
    setFeedback(null)
    try {
      const data = await operation()
      onChange(data)
      setFeedback({ message })
      return true
    } catch (error) {
      setFeedback({ message: error.message, warning: true })
      return false
    } finally {
      setBusy(false)
    }
  }
  return <Dialog title="Your profile" onClose={close} busy={busy}>
    <form className="form" onSubmit={event => {
      event.preventDefault()
      const values = Object.fromEntries(new FormData(event.currentTarget))
      save(() => request('/profile', { method: 'PATCH', body: {
        city: values.city.trim() || null, diet: values.diet,
        allergens: values.allergens.split(',').map(tag => tag.trim()).filter(Boolean),
        budget: values.budget ? Number(values.budget) : null,
      } }), 'Preferences saved.')
    }}>
      <div className="form-grid">
        <label>City<input name="city" defaultValue={profile.city || ''} placeholder="Bengaluru" maxLength={100} /></label>
        <label>Diet<select name="diet" defaultValue={profile.diet}><option value="veg">Vegetarian</option><option value="jain">Jain</option><option value="eggetarian">Eggetarian</option><option value="nonveg">Non-vegetarian</option></select></label>
        <label>Allergens<input name="allergens" defaultValue={profile.allergens.join(', ')} placeholder="Peanut, dairy" /></label>
        <label>Default budget (₹)<input name="budget" type="number" min="0" max="10000000" step="1" defaultValue={profile.budget ?? ''} /></label>
      </div>
      <button className="primary" disabled={busy}>Save preferences</button>
    </form>
    <section className="profile-addresses">
      <div className="line"><h3>Delivery addresses</h3><button className="text-button" disabled={busy} onClick={() => setAdding(value => !value)}>{adding ? 'Hide form' : 'Add address'}</button></div>
      <ul className="address-list">{profile.addresses.map(item => <li className="line" key={item.id}>
        <div><strong>{item.label}</strong><p className="muted small">{item.address_line}, {item.city}</p></div>
        {item.id === profile.default_address_id ? <span className="pill">Default</span> : <button className="secondary compact" disabled={busy} onClick={() => save(async () => {
          await request('/profile/addresses/' + encodeURIComponent(item.id) + '/default', { method: 'POST' })
          return request('/profile')
        }, 'Default address updated.')}>Set default</button>}
      </li>)}</ul>
      {adding && <form className="form" onSubmit={async event => {
        event.preventDefault()
        const values = Object.fromEntries(new FormData(event.currentTarget))
        if (await save(async () => {
          await request('/profile/addresses', { method: 'POST', body: {
            label: values.label, address_line: values.address_line, city: values.city,
            latitude: Number(coords.latitude), longitude: Number(coords.longitude), is_default: true,
          } })
          return request('/profile')
        }, 'Address saved and set as default.')) setAdding(false)
      }}>
        <div className="form-grid">
          <label>Label<input name="label" defaultValue="Home" maxLength={50} required /></label>
          <label>City<input name="city" defaultValue={profile.city || ''} maxLength={100} required /></label>
        </div>
        <label>Street address<input name="address_line" autoComplete="street-address" maxLength={1000} required /></label>
        <div className="form-grid">
          <label>Latitude<input type="number" step="any" min="-90" max="90" required value={coords.latitude} onChange={event => setCoords({ ...coords, latitude: event.target.value })} /></label>
          <label>Longitude<input type="number" step="any" min="-180" max="180" required value={coords.longitude} onChange={event => setCoords({ ...coords, longitude: event.target.value })} /></label>
        </div>
        <p className="muted small">Genie uses the coordinates to estimate delivery time.</p>
        <div className="form-actions">
          {navigator.geolocation && <button className="secondary" disabled={busy} type="button" onClick={() => navigator.geolocation.getCurrentPosition(
            ({ coords }) => setCoords({ latitude: coords.latitude.toFixed(6), longitude: coords.longitude.toFixed(6) }),
            () => setFeedback({ message: 'Location is unavailable. Enter latitude and longitude above.', warning: true }),
            { timeout: 10000 }
          )}>Use my location</button>}
          <button className="primary" disabled={busy}>Save address</button>
        </div>
      </form>}
    </section>
    {feedback && <p className={'notice ' + (feedback.warning ? 'warning' : '')} role={feedback.warning ? 'alert' : 'status'}>{feedback.message}</p>}
    <button className="text-button back-button" disabled={busy} onClick={signOut}>Sign out</button>
  </Dialog>
}

export function Orders({ request, selected, onSelect, close }) {
  const [list, setList] = useState([])
  const [detail, setDetail] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [confirm, setConfirm] = useState(false)
  const [cancelling, setCancelling] = useState(false)
  const [more, setMore] = useState(false)
  const [paging, setPaging] = useState(false)
  const history = detail?.order.order_id === selected ? detail : null
  const order = history?.order
  useEffect(() => {
    const controller = new AbortController()
    const signal = controller.signal
    setLoading(true)
    setConfirm(false)
    setError('')
    setDetail(null)
    const path = selected ? '/orders/' + encodeURIComponent(selected) : '/orders'
    function load() {
      request(path, { signal }).then(data => {
        if (signal.aborted) return
        if (selected) setDetail(data)
        else { setList(data); setMore(data.length === 20) }
        setError('')
      }).catch(error => { if (!signal.aborted) setError(error.message) }).finally(() => {
        if (!signal.aborted) setLoading(false)
      })
    }
    load()
    const timer = selected ? setInterval(load, 8000) : null
    return () => { controller.abort(); if (timer) clearInterval(timer) }
  }, [selected, request])
  return <Dialog title={selected ? 'Track order' : 'My orders'} onClose={close} busy={cancelling}>
    {loading && <p role="status">Loading orders…</p>}
    {error && <p role="alert" className="notice warning">{error}</p>}
    {!selected && !loading && !error && <>
      {list.length === 0 && <p className="muted">Your orders will appear here after checkout.</p>}
      <ul className="order-list">{list.map(item => <li key={item.order_id}><button className="secondary order-row" onClick={() => onSelect(item.order_id)}>
        <span><strong>{item.items.map(line => line.dish.name).join(', ') || 'Order'}</strong><small>{new Date(item.created_at).toLocaleDateString('en-IN')}</small></span>
        <b>{money(item.total_paise)} →</b>
      </button></li>)}</ul>
      {more && <button className="secondary" disabled={paging} onClick={async () => {
        setPaging(true)
        try {
          const page = await request('/orders?offset=' + list.length)
          setList(last => [...last, ...page.filter(item => !last.some(old => old.order_id === item.order_id))])
          setMore(page.length === 20)
        } catch (error) { setError(error.message) }
        finally { setPaging(false) }
      }}>{paging ? 'Loading…' : 'Show more orders'}</button>}
    </>}
    {selected && <>
      <button className="text-button" disabled={cancelling} onClick={() => onSelect(null)}>← All orders</button>
      {order && <>
        <p className="notice"><strong>{statusLabel[order.status]}</strong>{order.estimated_delivery_minutes != null && !['CANCELLED', 'DELIVERED'].includes(order.status) && ' · Estimated ' + order.estimated_delivery_minutes + ' min'}</p>
        <p className="muted small order-id">Order {order.order_id}</p>
        <ol className="timeline">{history.status_history.map(event => <li key={event.status} className="line"><span>{statusLabel[event.status]}</span><small>{time(event.timestamp)}</small></li>)}</ol>
        <Items items={order.items} />
        <p className="line total"><strong>Total</strong><strong>{money(order.total_paise)}</strong></p>
        {['PLACED', 'ACCEPTED'].includes(order.status) && (!confirm ? <button className="secondary" onClick={() => setConfirm(true)}>Cancel order</button> : <div className="notice warning">
          <p>Cancel this order?</p>
          <div className="form-actions"><button className="primary" disabled={cancelling} onClick={async () => {
            setCancelling(true)
            setError('')
            try {
              await request('/orders/' + order.order_id + '/cancel', { method: 'POST' })
              setDetail(await request('/orders/' + order.order_id))
              setConfirm(false)
            } catch (error) { setError(error.message) }
            finally { setCancelling(false) }
          }}>{cancelling ? 'Cancelling…' : 'Yes, cancel'}</button><button className="secondary" disabled={cancelling} onClick={() => setConfirm(false)}>Keep order</button></div>
        </div>)}
      </>}
    </>}
  </Dialog>
}
