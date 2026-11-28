"""Inline keyboards for the Telegram bot dialogs.

Callback data conventions:

  - ``sub:prog:<code>`` — program selected in the subscription FSM;
  - ``sub:prog:any``    — "any program" selected;
  - ``sub:del:<id>``    — delete subscription with this id;
  - ``noop``            — decorative button.
"""
from __future__ import annotations

from aiogram.utils.keyboard import InlineKeyboardBuilder

from app.repositories.reference_repo import PROGRAM_CATALOG

CANCEL_CALLBACK = "sub:cancel"


def program_keyboard() -> InlineKeyboardBuilder:
    """Program picker: 8 programs + «any program» + cancel."""
    builder = InlineKeyboardBuilder()
    for code, (title, _, _) in sorted(PROGRAM_CATALOG.items(), key=lambda kv: kv[0]):
        builder.button(text=title, callback_data=f"sub:prog:{code}")
    builder.button(text="Любая программа", callback_data="sub:prog:any")
    builder.button(text="✖️ Отмена", callback_data=CANCEL_CALLBACK)
    builder.adjust(1)
    return builder


def subscription_list_keyboard(subscription_ids: list[int]) -> InlineKeyboardBuilder:
    """One delete button per subscription («❌ №12 LED→KGD»)."""
    builder = InlineKeyboardBuilder()
    for sub_id in subscription_ids:
        builder.button(
            text=f"❌ Удалить №{sub_id}",
            callback_data=f"sub:del:{sub_id}",
        )
    builder.adjust(1)
    return builder


def cancel_keyboard() -> InlineKeyboardBuilder:
    builder = InlineKeyboardBuilder()
    builder.button(text="✖️ Отмена", callback_data=CANCEL_CALLBACK)
    return builder
