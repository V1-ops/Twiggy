"""Conversation memory and the public chat response."""

from dataclasses import dataclass, field
from typing import TypedDict
from uuid import UUID, uuid4

from pydantic import BaseModel, Field

from ..mcp.contracts import Cart, Dish, Order, PreviewOrderOutput
from .language import Preferences


class Option(BaseModel):
    restaurant: str
    dish: Dish
    total_for_one_paise: int | None = None
    eta_minutes: int | None = None


@dataclass
class Conversation:
    id: UUID = field(default_factory=uuid4)
    preferences: Preferences = field(default_factory=Preferences)
    options: list[Option] = field(default_factory=list)
    quantity: int = 1
    replacement: str | None = None
    pending_edit: tuple[str, int, str] | None = None
    item_names: dict[str, str] = field(default_factory=dict)
    preview: PreviewOrderOutput | None = None
    awaiting_extra: bool = False
    order_id: str | None = None

    def clear_review(self):
        self.preview = None
        self.awaiting_extra = False

    def clear_choices(self):
        self.options = []
        self.pending_edit = None
        self.item_names = {}
        self.quantity = 1
        self.replacement = None


class Reply(BaseModel):
    message: str
    status: str
    options: list[Option] = Field(default_factory=list)
    cart: Cart | None = None
    expires_at: str | None = None
    order: Order | None = None
    error_code: str | None = None


class ChatResponse(Reply):
    conversation_id: UUID
    tools: list[str]


class Turn(TypedDict, total=False):
    chat: Conversation
    text: str
    action: str
    target: str
    quantity: int
    reply: Reply


def respond(status: str, message: str, **data):
    return {"reply": Reply(status=status, message=message, **data)}


def money(paise: int) -> str:
    return f"₹{paise // 100:,}" + (f".{paise % 100:02}" if paise % 100 else "")


def summary(cart: Cart) -> str:
    if not cart.items:
        return "Your cart is empty."
    lines = [f"{item.quantity} × {item.dish.name} ({money(item.line_total_paise)})" for item in cart.items]
    lines.append(f"Delivery {money(cart.delivery_fee_paise)}, other fees {money(cart.other_fees_paise)}.")
    lines.append(f"Total {money(cart.total_paise)}.")
    if cart.estimated_delivery_minutes is not None:
        lines.append(f"Estimated delivery in {cart.estimated_delivery_minutes} minutes.")
    return "\n".join(lines)
