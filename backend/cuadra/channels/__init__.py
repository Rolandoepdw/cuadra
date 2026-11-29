"""Channel adapters. Telegram userbot now; WhatsApp in Phase 2.

Each adapter module exposes the async methods of `base.Channel`
(`send_text/send_image/send_audio/typing`) plus `start()/stop()/mode()` and the
inbound wiring. Adapters are imported lazily so the package stays import-light.

There is a single Telegram account: the operator's userbot. The Bot API was
retired because Telegram does not allow the group/admin use Cuadra needs.
"""


def get_adapter(channel: str, identity: str | None = None):
    """Return the adapter module for a channel.

    ``identity`` is kept in the signature for callers that still pass the
    stored conversation identity; migration 025 rewrites it to ``userbot``.
    """
    if channel == "telegram":
        return get_sender("userbot")
    return None


def get_sender(sender: str):
    """Return the outbound adapter for a sender identity."""
    if sender in (None, "", "userbot"):
        from cuadra.channels import telegram_user

        return telegram_user
    return None
