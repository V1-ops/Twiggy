"""One LangGraph run handles one message. Human replies arrive on later runs."""

import logging
import re
from datetime import datetime, timezone

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from ..commerce.rules import diet_compatible, matching_allergens
from .language import NUMBER, Preferences, number, parse_search, understand
from .state import Option, Turn, money, respond, summary
from .tools import CommerceTools

logger = logging.getLogger(__name__)

YES = {"yes", "yes please", "confirm", "i confirm", "yes place it", "yes, place it",
       "confirm order", "yes, place the order", "yes place the order", "approve"}
EXTRA = {"approve high value", "approve high-value order", "i approve this high-value order"}
CHECKOUT = {"checkout", "check out", "preview", "preview order", "preview my order",
            "place order", "place my order", "place the order", "order now", "order it"}
ORDINALS = {"first": "1", "second": "2", "third": "3", "fourth": "4", "fifth": "5"}


def interpret(state: Turn):
    """Recognize control messages exactly. Free text can only reach search."""
    chat, text = state["chat"], state["text"]
    pending = chat.pending_edit
    chat.pending_edit = None
    if pending and text in chat.item_names:
        action, quantity, replacement = pending
        return {"action": action, "quantity": quantity, "target": chat.item_names[text],
                "text": replacement}
    if text in YES | EXTRA:
        return {"action": "approve"}
    chat.clear_review()
    if text in {"no", "no thanks", "stop", "never mind", "nevermind", "cancel", "don't order"}:
        chat.clear_choices()
        return respond("stopped", "Checkout stopped. Your cart is unchanged.")
    if text in CHECKOUT:
        return {"action": "preview"}
    if text in {"cart", "my cart", "view cart", "show cart", "show my cart", "what's in my cart"}:
        return {"action": "cart"}
    order = re.fullmatch(r"(track|cancel|where is|where's|status of)(?: (?:my |the )?order)?(?: ([\da-f-]{36}))?", text)
    if order:
        return {"action": "orders", "target": order[2] or chat.order_id or ""}
    menu = re.fullmatch(r"(?:show (?:me )?)?(?:the )?menu(?: (?:for |of )?(r\d+))?", text)
    if menu:
        return {"action": "menu", "target": (menu[1] or "").upper()}
    select = re.fullmatch(r"(?:(?:add|choose|select|take|i want) )?(?:the )?(?:option )?(\d+|first|second|third|fourth|fifth)(?: one)?(?: to (?:my )?cart)?", text)
    if select:
        return {"action": "select", "target": ORDINALS.get(select[1], select[1])}
    if text in {"add it", "add to cart", "add it to my cart", "add that"}:
        return {"action": "select", "target": "1" if len(chat.options) == 1 else "0"}
    edit = re.fullmatch(rf"(?:make|change|set) (.+?) (?:to )?({NUMBER})(?: please)?", text)
    if edit:
        return {"action": "edit", "target": edit[1], "quantity": number(edit[2])}
    if text.startswith("remove "):
        return {"action": "edit", "target": text.removeprefix("remove "), "quantity": 0}
    swap = re.fullmatch(r"(?:swap|replace) (.+?) (?:for|with) (.+)", text)
    if swap:
        return {"action": "swap", "target": swap[1], "text": swap[2]}
    if text in {"hi", "hello", "help", "something nice", "anything", "something",
                "add", "swap", "make it", "order", "ok", "sure"}:
        return respond("clarify", "Which dish, cuisine or budget would you like?")
    chat.clear_choices()
    return {"action": "search"}


def offer(chat, options):
    chat.options = options[:5]
    if not chat.options:
        return respond("no_match", "I couldn't find an available match within your restrictions. "
                       "Would you like to try another dish or cuisine?")
    lines = []
    for index, item in enumerate(chat.options, 1):
        price = (f"{money(item.total_for_one_paise)} for one with fees"
                 if item.total_for_one_paise is not None else f"{money(item.dish.price_paise)} before fees")
        eta = f", {item.eta_minutes} min" if item.eta_minutes is not None else ""
        lines.append(f"{index}. {item.dish.name} at {item.restaurant} — {price}{eta}")
    action = "swap in" if chat.replacement else "add"
    lines.append(f"Which option should I {action}? Quantity {chat.quantity}. Reply with its number.")
    return respond("choices", "\n".join(lines), options=chat.options)


async def search(state: Turn, runtime: Runtime[CommerceTools]):
    chat = state["chat"]
    request = await understand(state["text"])
    if not request.model_dump(exclude_defaults=True):
        return respond("clarify", "What dish or cuisine sounds good?")
    request.tighten(chat.preferences)
    filters = request.filters()
    chat.preferences.tighten(request)
    chat.quantity = request.quantity
    found = await runtime.context.call("search_restaurants", **filters.model_dump(exclude_none=True))
    if not found.restaurants and request.query:
        literal_query = parse_search(state["text"]).query
        if literal_query and literal_query.casefold() != request.query.casefold():
            filters.query = literal_query
            found = await runtime.context.call("search_restaurants", **filters.model_dump(exclude_none=True))
    options = [Option(restaurant=row.name, dish=match.dish,
                      total_for_one_paise=match.final_total_paise, eta_minutes=match.estimated_delivery_minutes)
               for row in found.restaurants for match in row.matching_dishes
               if not request.over_budget(match.final_total_paise + (request.quantity - 1) * match.dish.price_paise)]
    options.sort(key=lambda item: (-item.dish.rating, item.dish.price_paise, item.dish.dish_id))
    return offer(chat, options)


async def menu(state: Turn, runtime: Runtime[CommerceTools]):
    chat = state["chat"]
    ids = {opt.dish.restaurant_id for opt in chat.options}
    restaurant = state["target"] or (ids.pop() if len(ids) == 1 else None)
    if not restaurant:
        return respond("clarify", "Which restaurant ID should I show the menu for?")
    chat.clear_choices()
    prefs = chat.preferences
    result = await runtime.context.call("get_menu", restaurant_id=restaurant,
                                        diet=prefs.diet, exclude_allergens=prefs.exclude_allergens)
    if not result.is_open:
        return respond("no_match", "That restaurant is closed. Would you like another restaurant?")
    return offer(chat, [Option(restaurant=result.name, dish=d) for d in result.dishes
                        if d.available and not prefs.over_budget(d.price_paise)])


async def update(chat, tools, dish, quantity, replace=None):
    prefs = chat.preferences
    if quantity and not diet_compatible(dish.veg_type, dish.jain_friendly, prefs.diet):
        return respond("no_match", "That dish conflicts with your requested diet.")
    result = await tools.call("add_to_cart", restaurant_id=dish.restaurant_id, dish_id=dish.dish_id,
                              quantity=quantity, replace_dish_id=replace,
                              exclude_allergens=prefs.exclude_allergens,
                              budget_paise=prefs.budget_paise, budget_is_exclusive=prefs.budget_is_exclusive)
    chat.clear_choices()
    return respond("cart", summary(result.cart), cart=result.cart)


async def choose(state: Turn, runtime: Runtime[CommerceTools]):
    chat = state["chat"]
    index = int(state["target"]) - 1
    if not 0 <= index < len(chat.options):
        return respond("clarify", "Which option number should I use? Search for a dish to see options.",
                       options=chat.options)
    return await update(chat, runtime.context, chat.options[index].dish, chat.quantity, chat.replacement)


async def cart(state: Turn, runtime: Runtime[CommerceTools]):
    chat, tools = state["chat"], runtime.context
    view = await tools.call("view_cart")
    current = view.cart
    if state["action"] == "cart":
        return respond("cart", "\n".join([summary(current)] + [w.message for w in view.warnings]), cart=current)
    target = state["target"].removeprefix("the ")
    items = [i for i in current.items if target == i.dish.dish_id.casefold()]
    if not items:
        items = [i for i in current.items if target in {"it", "that", "this"} or
                 target in i.dish.name.casefold()]
    if len(items) != 1:
        chat.clear_choices()
        if not current.items:
            return respond("clarify", "Your cart is empty. Which dish would you like?", cart=current)
        chat.pending_edit = (state["action"], state.get("quantity", 0), state["text"])
        choices = []
        for index, line in enumerate(current.items, 1):
            dish = line.dish
            choices.append(f"{index}. {dish.name} ({dish.dish_id})")
            for key in (str(index), dish.dish_id.casefold()):
                chat.item_names[key] = dish.dish_id.casefold()
            if sum(i.dish.name.casefold() == dish.name.casefold() for i in current.items) == 1:
                chat.item_names[dish.name.casefold()] = dish.dish_id.casefold()
        return respond("clarify", "Which cart item do you mean? Reply with its number.\n"
                       + "\n".join(choices), cart=current)
    item = items[0]
    if state["action"] == "edit":
        if state["quantity"] > 20:
            return respond("clarify", "Choose a quantity from 0 to 20.")
        return await update(chat, tools, item.dish, state["quantity"])
    # Resolve replacements against the current restaurant, then use one atomic edit.
    chat.clear_choices()
    request = await understand(state["text"])
    chat.preferences.tighten(request)
    prefs = chat.preferences
    result = await tools.call("get_menu", restaurant_id=item.dish.restaurant_id,
                              diet=prefs.diet, exclude_allergens=prefs.exclude_allergens)
    existing = {line.dish.dish_id for line in current.items}
    options = []
    for dish in result.dishes:
        if not result.is_open or not dish.available or dish.dish_id in existing:
            continue
        total = current.total_paise - item.line_total_paise + dish.price_paise * item.quantity
        if prefs.over_budget(total) or (current.budget_paise is not None and total > current.budget_paise):
            continue
        if request.query and request.query.casefold() not in dish.name.casefold():
            continue
        if "less spicy" in state["text"]:
            if dish.spice_level >= item.dish.spice_level:
                continue
        elif request.max_spice_level is not None and dish.spice_level > request.max_spice_level:
            continue
        if request.min_spice_level is not None and dish.spice_level < request.min_spice_level:
            continue
        options.append(Option(restaurant=result.name, dish=dish))
    if len(options) == 1:
        return await update(chat, tools, options[0].dish, item.quantity, item.dish.dish_id)
    chat.replacement, chat.quantity = item.dish.dish_id, item.quantity
    return offer(chat, options)


async def preview(state: Turn, runtime: Runtime[CommerceTools]):
    chat = state["chat"]
    chat.clear_choices()
    review = await runtime.context.call("preview_order")
    prefs, cart = chat.preferences, review.cart
    for item in cart.items:
        dish = item.dish
        if (not diet_compatible(dish.veg_type, dish.jain_friendly, prefs.diet)
                or matching_allergens(dish.allergens, prefs.exclude_allergens)):
            logger.info("event=checkout_preview_blocked reason=diet_or_allergen_constraint")
            return respond("blocked", "Your cart conflicts with the requested diet or allergens. Please edit it.", cart=cart)
    if prefs.over_budget(cart.total_paise):
        logger.info("event=checkout_preview_blocked reason=budget_constraint")
        return respond("blocked", "The cart exceeds your requested budget.", cart=cart)
    if prefs.max_delivery_minutes and (cart.estimated_delivery_minutes is None or
                                       cart.estimated_delivery_minutes > prefs.max_delivery_minutes):
        logger.info("event=checkout_preview_blocked reason=delivery_time_constraint")
        return respond("blocked", "The cart doesn't meet your delivery time. Please edit it.", cart=cart)
    chat.preview = review
    return respond("awaiting_approval", summary(cart) + "\nPlace this order? Reply yes or no.",
                   cart=cart, expires_at=review.expires_at)


async def approve(state: Turn, runtime: Runtime[CommerceTools]):
    chat, text = state["chat"], state["text"]
    review = chat.preview
    if not review:
        return respond("clarify", "Please request checkout to review your cart first.")
    if datetime.now(timezone.utc) >= datetime.fromisoformat(review.expires_at):
        logger.info("event=checkout_approval_rejected reason=preview_expired")
        chat.clear_review()
        return respond("blocked", "Your preview expired. Request checkout again.", error_code="CONFIRMATION_EXPIRED")
    if not chat.awaiting_extra and text in EXTRA:
        return respond("awaiting_approval", "Review the cart and reply yes or no first.", cart=review.cart)
    if review.requires_extra_confirmation and (not chat.awaiting_extra or text not in EXTRA):
        chat.awaiting_extra = True
        return respond("awaiting_extra_approval",
                       f"The total is {money(review.cart.total_paise)}, above ₹2,000. "
                       "Reply “approve high value” to place this order or “no” to stop.",
                       cart=review.cart, expires_at=review.expires_at)
    receipt = await runtime.context.call("place_order", confirmation_id=review.confirmation_id,
                                         idempotency_key=f"genie-{review.confirmation_id}",
                                         high_value_approved=chat.awaiting_extra)
    chat.clear_review()
    chat.preferences = Preferences()
    chat.order_id = receipt.order.order_id
    return respond("placed", f"Order {chat.order_id} placed for {money(receipt.order.total_paise)}.",
                   order=receipt.order)


async def orders(state: Turn, runtime: Runtime[CommerceTools]):
    order_id = state["target"]
    if not order_id:
        return respond("clarify", "Which order? Include the order ID after track or cancel.")
    if state["text"].startswith("cancel"):
        await runtime.context.call("cancel_order", order_id=order_id)
        return respond("cancelled", f"Order {order_id} cancelled.")
    result = await runtime.context.call("track_order", order_id=order_id)
    return respond("tracking", f"Order {order_id} is {result.order.status}.", order=result.order)


def build_graph():
    graph = StateGraph(Turn, context_schema=CommerceTools)
    graph.add_node("interpret", interpret)
    graph.add_edge(START, "interpret")
    nodes = {"search": search, "menu": menu, "select": choose, "cart": cart,
             "preview": preview, "approve": approve, "orders": orders}
    for name, fn in nodes.items():
        graph.add_node(name, fn)
        graph.add_edge(name, END)
    graph.add_conditional_edges("interpret", lambda state: state.get("action", END),
                                {**{name: name for name in nodes}, "edit": "cart", "swap": "cart", END: END})
    return graph.compile()


genie = build_graph()
