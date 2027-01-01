from ._base import *  # noqa: F403
from .visibility import (
    blocked_peer_ids,
    conversation_muted_ids,
    conversation_pinned_ids,
    message_is_visible,
    visible_message_queryset,
)


def _iso_or_none(value):
    return value.isoformat() if value else None

def visible_shared_post_ids(messages, viewer):
    shared_ids = {
        pm.shared_message_id
        for pm in messages
        if not pm.deleted and pm.shared_message_id
    }
    if not shared_ids:
        return set()
    if viewer is None:
        return set(
            Message.objects.filter(
                pk__in=shared_ids,
                author__is_active=True,
                author__banned=False,
            ).values_list('pk', flat=True)
        )
    return set(visible_message_queryset(viewer).filter(pk__in=shared_ids).values_list('pk', flat=True))

def serialize_shared_post(pm, viewer=None, visible_ids=None):
    if pm.deleted or not pm.shared_message_id:
        return None
    shared = pm.shared_message
    if shared is None:
        return {'id': pm.shared_message_id, 'available': False}
    visible = True
    if visible_ids is not None:
        visible = shared.pk in visible_ids
    elif viewer is not None:
        visible = message_is_visible(viewer, shared.pk)
    elif shared.author.banned or not shared.author.is_active:
        visible = False
    if not visible:
        return {'id': shared.pk, 'available': False}
    return {
        'id': shared.pk,
        'available': True,
        'author': shared.author.username,
        'text': shared.text,
        'url': reverse('post_detail', kwargs={'pk': shared.pk}),
    }

def serialize_private_message(pm, viewer=None, visible_ids=None):
    deleted = bool(pm.deleted)
    if deleted:
        message = ''
        images = []
        edited_at = None
        shared_post = None
    else:
        message = pm.text
        images = [image.image.url for image in pm.images.all()]
        edited_at = _iso_or_none(pm.edited_at)
        shared_post = serialize_shared_post(pm, viewer=viewer, visible_ids=visible_ids)
    return {
        'id': pm.id,
        'sender': pm.sender.username,
        'receiver': pm.receiver.username,
        'message': message,
        'images': images,
        'read': pm.read,
        'read_at': _iso_or_none(pm.read_at),
        'edited_at': edited_at,
        'deleted': deleted,
        'created_at': pm.created_at.isoformat(),
        'shared_post': shared_post,
    }

def private_message_queryset():
    return PrivateMessage.objects.select_related(
        'sender',
        'receiver',
        'shared_message',
        'shared_message__author',
    ).prefetch_related('images')

def unread_count_for(user):
    if not user or not getattr(user, 'is_authenticated', False):
        return 0
    queryset = PrivateMessage.objects.filter(
        receiver=user,
        read=False,
        sender__is_active=True,
        sender__banned=False,
    )
    blocked_ids = blocked_peer_ids(user)
    if blocked_ids:
        queryset = queryset.exclude(sender_id__in=blocked_ids)
    muted_chat_ids = conversation_muted_ids(user)
    if muted_chat_ids:
        queryset = queryset.exclude(sender_id__in=muted_chat_ids)
    return queryset.count()

def visible_private_messages(user):
    queryset = private_message_queryset().filter(Q(sender=user) | Q(receiver=user)).filter(
        sender__is_active=True,
        sender__banned=False,
        receiver__is_active=True,
        receiver__banned=False,
    )
    blocked_ids = blocked_peer_ids(user)
    if blocked_ids:
        queryset = queryset.exclude(sender_id__in=blocked_ids).exclude(receiver_id__in=blocked_ids)
    return queryset

def thread_queryset(user, other):
    return visible_private_messages(user).filter(
        Q(sender=user, receiver=other) | Q(sender=other, receiver=user)
    ).order_by('id')

def conversations_for(user):
    base = PrivateMessage.objects.filter(Q(sender=user) | Q(receiver=user)).filter(
        sender__is_active=True,
        sender__banned=False,
        receiver__is_active=True,
        receiver__banned=False,
    )
    blocked_ids = blocked_peer_ids(user)
    if blocked_ids:
        base = base.exclude(sender_id__in=blocked_ids).exclude(receiver_id__in=blocked_ids)

    incoming = base.filter(receiver=user).values('sender_id').annotate(
        last_id=Max('id'),
        unread_count=Count('id', filter=Q(read=False)),
    )
    outgoing = base.filter(sender=user).values('receiver_id').annotate(
        last_id=Max('id'),
    )
    pinned_ids = conversation_pinned_ids(user)
    muted_chat_ids = conversation_muted_ids(user)

    summary = {}
    for row in incoming:
        summary[row['sender_id']] = {
            'last_id': row['last_id'],
            'unread_count': row['unread_count'],
        }
    for row in outgoing:
        entry = summary.get(row['receiver_id'])
        if entry is None:
            summary[row['receiver_id']] = {'last_id': row['last_id'], 'unread_count': 0}
        elif row['last_id'] > entry['last_id']:
            entry['last_id'] = row['last_id']

    last_ids = [entry['last_id'] for entry in summary.values()]
    messages_by_id = {
        pm.id: pm
        for pm in PrivateMessage.objects.filter(id__in=last_ids)
        .select_related('sender', 'receiver')
        .prefetch_related('images')
    }

    result = []
    for other_id, entry in summary.items():
        pm = messages_by_id.get(entry['last_id'])
        if pm is None:
            continue
        other = pm.receiver if pm.sender_id == user.id else pm.sender
        result.append({
            'user': other,
            'last_message': pm,
            'unread_count': entry['unread_count'],
            'sort_id': entry['last_id'],
            'pinned': other.id in pinned_ids,
            'muted': other.id in muted_chat_ids,
        })
    result.sort(key=lambda item: (not item['pinned'], -item['sort_id']))
    return result

def conversation_preview_text(pm, viewer):
    if pm.deleted:
        preview = 'Message deleted'
    elif pm.text:
        preview = pm.text[:48] + ('…' if len(pm.text) > 48 else '')
    elif pm.shared_message_id:
        preview = 'Shared a post'
    elif pm.images.all():
        preview = 'Photo'
    else:
        preview = ''
    if pm.sender_id == viewer.id:
        return f'You: {preview}' if preview else 'You:'
    return preview

def serialize_conversation(conv, viewer):
    last = conv['last_message']
    other = conv['user']
    return {
        'username': other.username,
        'unread_count': conv['unread_count'],
        'pinned': conv['pinned'],
        'muted': conv['muted'],
        'last_id': conv['sort_id'],
        'preview': conversation_preview_text(last, viewer),
        'created_at': last.created_at.isoformat(),
        'profile_picture': other.profile_picture.url if other.profile_picture else '',
    }

def search_private_messages(user, term, limit=50):
    term = (term or '').strip()
    if not term:
        return []
    queryset = (
        visible_private_messages(user)
        .filter(deleted=False, text__icontains=term)
        .order_by('-id')[:limit]
    )
    results = []
    for pm in queryset:
        other = pm.receiver if pm.sender_id == user.pk else pm.sender
        results.append({
            'message': pm,
            'other': other,
        })
    return results

def mark_thread_read(user, other):
    unread = PrivateMessage.objects.filter(sender=other, receiver=user, read=False)
    if unread.exists():
        unread.update(read=True, read_at=timezone.now())

