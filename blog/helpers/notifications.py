from ._base import *  # noqa: F403
from .visibility import blocked_peer_ids, is_blocked_between, is_muted, muted_peer_ids, visible_message_queryset

NOTIFY_PREF_FIELDS = {
    Notification.KIND_LIKE: 'notify_likes',
    Notification.KIND_REPLY_LIKE: 'notify_likes',
    Notification.KIND_REPLY: 'notify_replies',
    Notification.KIND_MENTION: 'notify_mentions',
    Notification.KIND_FOLLOW: 'notify_follows',
    Notification.KIND_QUOTE: 'notify_quotes',
}


def can_notify(recipient, actor, message=None, kind=None):
    if not recipient or not actor or recipient.pk == actor.pk:
        return False
    if recipient.banned or not recipient.is_active or actor.banned or not actor.is_active:
        return False
    if is_blocked_between(recipient, actor):
        return False
    if is_muted(recipient, actor):
        return False
    pref_field = NOTIFY_PREF_FIELDS.get(kind)
    if pref_field and not getattr(recipient, pref_field, True):
        return False
    if message is not None:
        if message.author.banned or not message.author.is_active:
            return False
        if message.hidden_from.filter(pk=recipient.pk).exists():
            return False
        if is_blocked_between(recipient, message.author):
            return False
    return True

def notify(*, recipient, actor, kind, message=None, reply=None):
    if not can_notify(recipient, actor, message=message, kind=kind):
        return None
    return Notification.objects.create(
        recipient=recipient,
        actor=actor,
        kind=kind,
        message=message,
        reply=reply,
    )

def notify_post_mentions(message, previous_ids=None):
    previous_ids = set(previous_ids or [])
    for user in message.mentions.exclude(pk__in=previous_ids):
        notify(
            recipient=user,
            actor=message.author,
            kind=Notification.KIND_MENTION,
            message=message,
        )

def notify_reply_activity(reply, previous_mention_ids=None, notify_author=True):
    previous_mention_ids = set(previous_mention_ids or [])
    post = reply.message
    notified_ids = set()
    if notify_author:
        notify(
            recipient=post.author,
            actor=reply.author,
            kind=Notification.KIND_REPLY,
            message=post,
            reply=reply,
        )
        notified_ids.add(post.author_id)
        parent = reply.parent
        if parent is not None and parent.author_id not in notified_ids:
            notify(
                recipient=parent.author,
                actor=reply.author,
                kind=Notification.KIND_REPLY,
                message=post,
                reply=reply,
            )
            notified_ids.add(parent.author_id)
    for user in reply.mentions.exclude(pk__in=previous_mention_ids):
        notify(
            recipient=user,
            actor=reply.author,
            kind=Notification.KIND_MENTION,
            message=post,
            reply=reply,
        )

def clear_notifications(*, recipient, actor, kind, message=None):
    queryset = Notification.objects.filter(recipient=recipient, actor=actor, kind=kind)
    if message is not None:
        queryset = queryset.filter(message=message)
    queryset.delete()

def visible_notifications_for(user, *, with_related=True):
    if not user or not getattr(user, 'is_authenticated', False):
        return Notification.objects.none()
    queryset = Notification.objects.filter(recipient=user)
    if with_related:
        queryset = queryset.select_related(
            'actor',
            'message',
            'message__author',
            'reply',
            'reply__author',
        )
    queryset = queryset.filter(actor__is_active=True, actor__banned=False)
    blocked_ids = blocked_peer_ids(user)
    if blocked_ids:
        queryset = queryset.exclude(actor_id__in=blocked_ids)
    muted_ids = muted_peer_ids(user)
    if muted_ids:
        queryset = queryset.exclude(actor_id__in=muted_ids)
    visible_ids = visible_message_queryset(user).values('pk')
    queryset = queryset.filter(Q(message__isnull=True) | Q(message_id__in=visible_ids))
    queryset = queryset.filter(
        Q(reply__isnull=True)
        | Q(reply__author__is_active=True, reply__author__banned=False)
    )
    if blocked_ids:
        queryset = queryset.exclude(reply__author_id__in=blocked_ids)
    return queryset

def unread_notification_count_for(user):
    if not user or not getattr(user, 'is_authenticated', False):
        return 0
    return visible_notifications_for(user, with_related=False).filter(read=False).count()

