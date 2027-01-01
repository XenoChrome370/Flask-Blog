from ._base import *  # noqa: F403
from .visibility import is_blocked_between, message_is_visible, visible_replies_queryset


def media_access_for(user, relative_name):
    """Return (allowed, cache_control) for a stored media path."""
    name = (relative_name or '').lstrip('/')
    if not name or not user or not getattr(user, 'is_authenticated', False):
        return False, None

    staff = bool(getattr(user, 'is_staff', False))
    profile_owner = User.objects.filter(profile_picture=name).first()
    if profile_owner is not None:
        if staff or (profile_owner.is_active and not profile_owner.banned):
            return True, 'private, max-age=3600'
        return False, None

    message_image = (
        MessageImage.objects.select_related('message', 'message__author')
        .filter(image=name)
        .first()
    )
    if message_image is not None:
        if staff or message_is_visible(user, message_image.message_id):
            return True, 'private, max-age=3600'
        return False, None

    reply_image = (
        ReplyImage.objects.select_related('reply', 'reply__author', 'reply__message')
        .filter(image=name)
        .first()
    )
    if reply_image is not None:
        if staff:
            return True, 'private, max-age=3600'
        reply = reply_image.reply
        if (
            visible_replies_queryset(user).filter(pk=reply.pk).exists()
            and message_is_visible(user, reply.message_id)
        ):
            return True, 'private, max-age=3600'
        return False, None

    pm_image = (
        PrivateMessageImage.objects.select_related(
            'private_message',
            'private_message__sender',
            'private_message__receiver',
        )
        .filter(image=name)
        .first()
    )
    if pm_image is not None:
        pm = pm_image.private_message
        if staff:
            return True, 'private, no-store'
        if user.pk not in (pm.sender_id, pm.receiver_id):
            return False, None
        other = pm.receiver if pm.sender_id == user.pk else pm.sender
        if other.banned or not other.is_active or is_blocked_between(user, other):
            return False, None
        if pm.deleted:
            return False, None
        return True, 'private, no-store'

    return False, None

