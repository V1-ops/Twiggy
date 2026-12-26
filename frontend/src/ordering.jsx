import { useEffect, useRef, useState } from 'react'
import paneer from './assets/paneer.webp'
import biryani from './assets/biryani.webp'
import gobi from './assets/gobi.webp'
import dal from './assets/dal.webp'

export const money = paise => new Intl.NumberFormat('en-IN', {
  style: 'currency', currency: 'INR', minimumFractionDigits: paise % 100 === 0 ? 0 : 2,
}).format(paise / 100)
export const time = value => value && new Date(value).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })
export const statusLabel = {
  PLACED: 'Order placed', ACCEPTED: 'Restaurant accepted', PREPARING: 'Preparing',
  OUT_FOR_DELIVERY: 'Out for delivery', DELIVERED: 'Delivered', CANCELLED: 'Cancelled',
}
const toolLabel = {
  search_restaurants: 'Searching restaurants', get_menu: 'Opening menu', add_to_cart: 'Updating cart',
  view_cart: 'Checking cart', preview_order: 'Reviewing order', place_order: 'Placing order',
  track_order: 'Checking delivery status', cancel_order: 'Cancelling order',
}
const images = [
  [/^paneer tikka\b/i, paneer], [/^veg(?:etable)? biryani\b/i, biryani],
  [/^(chilli gobi|gobi manchurian)\b/i, gobi], [/^dal makhani\b/i, dal],
]

export function Brand() {
  return <div className="brand"><span className="brand-mark" aria-hidden="true">✦</span>twiggy</div>
}

export function Dialog({ title, children, onClose, busy }) {
  const ref = useRef(null)
  useEffect(() => {
    const dialog = ref.current
    const active = document.activeElement
    dialog.showModal()
    return () => {
      dialog.close()
      if (active instanceof HTMLElement && active.isConnected) active.focus()
    }
  }, [])
  return <dialog ref={ref} aria-label={title} onCancel={event => {
    event.preventDefault()
    if (!busy) onClose()
  }}>
    <header className="line dialog-title"><h2>{title}</h2><button className="icon-button" type="button" aria-label="Close" onClick={onClose} disabled={busy}>×</button></header>
    {children}
  </dialog>
}

function FoodCard({ option, index, onSend, disabled }) {
  const { dish, restaurant, eta_minutes, total_for_one_paise } = option
  const image = images.find(([pattern]) => pattern.test(dish.name))?.[1]
  return <article className={image ? 'dish' : 'dish no-photo'}>
    {image && <div className="dish-photo"><img src={image} alt="" loading="lazy" /></div>}
    <div className="dish-content">
      <div className="dish-heading"><h3>{index + 1}. {dish.name}</h3><span className="rating" aria-label={dish.rating + ' stars'}>★ {dish.rating.toFixed(1)}</span></div>
      <p className="muted">{restaurant}</p>
      <div className="tags">
        <span>{dish.jain_friendly ? 'Jain friendly' : { veg: 'Vegetarian', egg: 'Egg', nonveg: 'Non-vegetarian' }[dish.veg_type]}</span>
        {dish.spice_level >= 4 && <span>Spicy</span>}
        {eta_minutes != null && <span>{eta_minutes} min</span>}
      </div>
      {dish.allergens?.length > 0 && <p className="muted small">Contains {dish.allergens.join(', ')}</p>}
      <div className="line dish-action">
        <strong>{money(dish.price_paise)}</strong>
        <button type="button" className="secondary compact" onClick={() => onSend(String(index + 1), 'Choose ' + dish.name)} disabled={disabled}>Choose <span aria-hidden="true">＋</span></button>
      </div>
      {total_for_one_paise != null && <small className="muted">{money(total_for_one_paise)} including fees for one</small>}
    </div>
  </article>
}

export function Activity({ names, live }) {
  if (!names.length) return null
  return <details className="activity" open={live || undefined}>
    <summary>{live ? 'Genie is working' : 'Genie activity'}</summary>
    <ul>{names.map((name, index) => <li key={name + index}>{toolLabel[name] || name}</li>)}</ul>
  </details>
}

export function Chat({ messages, busy, tools, onSend, reset }) {
  const [draft, setDraft] = useState('')
  const last = useRef()
  useEffect(() => { last.current?.scrollIntoView({ block: 'nearest' }) }, [messages.length, busy])
  const prompts = ['Spicy vegetarian food under ₹400', 'Find a Jain dinner', 'Something mild under ₹500']
  const lastIndex = messages.length - 1
  return <section className="chat" aria-labelledby="chat-title">
    <header className="line section-header"><h1 id="chat-title">Chat with <em>Genie</em></h1><button className="text-button" disabled={busy} onClick={() => { setDraft(''); reset() }}>＋ New chat</button></header>
    <div className="transcript" aria-label="Conversation" aria-live="polite">
      <div className="genie-message">
        <div className="genie-avatar" aria-hidden="true">✦</div>
        <div><strong>Genie</strong><p>What are you in the mood for?</p></div>
      </div>
      {!messages.length && <div className="prompts">{prompts.map(prompt => <button key={prompt} className="secondary compact" onClick={() => onSend(prompt)} disabled={busy}>{prompt}</button>)}</div>}
      {messages.map((item, turn) => item.user ? <p key={turn} className="user-message">{item.user}</p> :
        <div key={turn} className="reply">
          <div className="genie-message"><div className="genie-avatar" aria-hidden="true">✦</div><div className="reply-body">
            <strong>Genie</strong><p>{item.options?.length ? item.message.split('\n').at(-1) : item.message}</p>
            <Activity names={item.tools || []} />
          </div></div>
          {item.options?.length > 0 && <div className="dish-grid">{item.options.map((option, index) =>
            <FoodCard key={option.dish.dish_id} option={option} index={index} onSend={onSend} disabled={busy || turn !== lastIndex} />)}</div>}
        </div>)}
      {busy && <div className="genie-message"><div className="genie-avatar" aria-hidden="true">✦</div><div role="status"><strong>Genie is thinking…</strong><Activity names={tools} live /></div></div>}
      <div ref={last} />
    </div>
    <form className="composer" onSubmit={event => {
      event.preventDefault()
      if (!draft.trim() || busy) return
      onSend(draft.trim())
      setDraft('')
    }}>
      <input aria-label="Message Genie" placeholder="Ask Genie about your meal…" value={draft} maxLength={1000} onChange={event => setDraft(event.target.value)} />
      <button className="primary send" type="submit" aria-label="Send message" disabled={busy || !draft.trim()}>↑</button>
    </form>
  </section>
}

export function Totals({ cart }) {
  return <dl className="bill">
    <div className="line"><dt>Subtotal</dt><dd>{money(cart.subtotal_paise)}</dd></div>
    <div className="line"><dt>Delivery fee</dt><dd>{money(cart.delivery_fee_paise)}</dd></div>
    {cart.other_fees_paise > 0 && <div className="line"><dt>Other fees</dt><dd>{money(cart.other_fees_paise)}</dd></div>}
    <div className="line total"><dt>Total</dt><dd>{money(cart.total_paise)}</dd></div>
  </dl>
}

export function Items({ items, change, disabled }) {
  return <ul className="items">{items.map(({ dish, quantity, line_total_paise }) =>
    <li className="line" key={dish.dish_id}>
      <div><strong>{dish.name}</strong>
        {change ? <div className="stepper">
          <button type="button" aria-label={'Decrease ' + dish.name} disabled={disabled} onClick={() => change(dish, quantity - 1)}>−</button>
          <span aria-label={'Quantity ' + quantity}>{quantity}</span>
          <button type="button" aria-label={'Increase ' + dish.name} disabled={disabled || quantity >= 20} onClick={() => change(dish, quantity + 1)}>+</button>
        </div> : <p className="muted small">Quantity {quantity}</p>}
      </div>
      <strong>{money(line_total_paise)}</strong>
    </li>)}</ul>
}

export function Cart({ data, disabled, change, review }) {
  const cart = data?.cart
  const quantity = cart?.items.reduce((sum, item) => sum + item.quantity, 0) || 0
  return <section className="cart-panel" aria-label="Your cart">
    <header className="line"><h2>Your cart</h2><span className="muted">{quantity} {quantity === 1 ? 'item' : 'items'}</span></header>
    {!quantity ? <p className="cart-empty">Choose a dish with Genie to start your cart.</p> : <>
      {cart.estimated_delivery_minutes != null && <p className="muted">Estimated delivery in {cart.estimated_delivery_minutes} min</p>}
      <Items items={cart.items} change={change} disabled={disabled} />
      <Totals cart={cart} />
      {cart.budget_paise != null && <p className={'notice ' + (cart.total_paise >= cart.budget_paise ? 'warning' : '')}>
        {cart.total_paise < cart.budget_paise ? money(cart.budget_paise - cart.total_paise) + ' under your budget' : 'Budget ' + money(cart.budget_paise)}
      </p>}
      {data.warnings?.map(warning => <p key={warning.code} className="notice warning">{warning.message}</p>)}
      <button className="primary full" onClick={review} disabled={disabled}>Review order <span aria-hidden="true">→</span></button>
    </>}
  </section>
}

export function Review({ review, address, sending, approve, close }) {
  const [now, setNow] = useState(Date.now)
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [])
  const extra = review.status === 'awaiting_extra_approval'
  const highValue = review.cart.total_paise > 200000
  const expired = review.expires_at && Date.parse(review.expires_at) <= now
  return <Dialog title={extra ? 'Confirm high value order' : 'Review order'} onClose={close} busy={sending}>
    {address && <p className="notice">{address.label} · {address.address_line}, {address.city}</p>}
    {review.cart.estimated_delivery_minutes != null && <p className="muted">Estimated delivery in {review.cart.estimated_delivery_minutes} min</p>}
    <Items items={review.cart.items} />
    <Totals cart={review.cart} />
    {review.expires_at && <p className={'notice ' + (expired ? 'warning' : '')}>{expired ? 'This review expired. Request a new review from your cart.' : 'Review expires at ' + time(review.expires_at)}</p>}
    {highValue && <p className="notice warning">{extra ? 'Approve this total to place your order.' : 'Orders above ₹2,000 require an extra approval.'}</p>}
    <p className="muted small">Simulated delivery. No payment is collected.</p>
    <button className="primary full" disabled={sending || expired} onClick={() => approve(extra ? 'approve high value' : 'yes', extra ? 'Approve high value order' : highValue ? 'Continue to extra approval' : 'Place order')}>
      {sending ? 'Confirming…' : extra ? 'Approve and place order' : highValue ? 'Continue to extra approval' : 'Place order'}
    </button>
    <button className="text-button back-button" disabled={sending} onClick={close}>Back to cart</button>
  </Dialog>
}
