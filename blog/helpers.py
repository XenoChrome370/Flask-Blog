import re
from urllib.parse import urlsplit

from django.core.paginator import Paginator
from django.db.models import Count, Exists, IntegerField, Max, OuterRef, Prefetch, Q, Subquery, Value
from django.db.models.functions import Coalesce
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.html import escape, format_html
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.safestring import mark_safe

from .constants import HASHTAG_PATTERN, MENTION_PATTERN
from .models import (
    Block,
    ConversationMute,
    ConversationPin,
    Hashtag,
    Message,
    MessageImage,
    Mute,
    Notification,
    PrivateMessage,
    PrivateMessageImage,
    Reply,
    ReplyImage,
    User,
)

BAD_WORDS = [
    'arse', 'arsehead', 'arsehole', 'ass', 'asshole', 'bastard', 'bitch',
    'bloody', 'bollocks', 'brotherfucker', 'bugger', 'bullshit',
    'child-fucker', 'cock', 'cocksucker', 'crap', 'cunt', 'dammit', 'damn',
    'damned', 'dick', 'dick-head', 'dickhead', 'dumb-ass', 'dumbass', 'dyke',
    'fag', 'faggot', 'father-fucker', 'fatherfucker', 'fuck', 'fucked',
    'fucker', 'fucking', 'goddammit', 'goddamn', 'goddamned',
    'goddamnit', 'godsdamn', 'horseshit', 'jackarse', 'jack-ass', 'jackass',
    'kike', 'mother-fucker', 'motherfucker', 'nigga', 'nigra',
    'pigfucker', 'piss', 'prick', 'pussy', 'shit', 'shite', 'sisterfuck',
    'sisterfucker', 'slut', 'spastic', 'tranny', 'twat', 'wanker',
]

_BAD_WORD_RE = re.compile(
    r'(?<!\w)(?:' + '|'.join(re.escape(w) for w in sorted(set(BAD_WORDS), key=len, reverse=True)) + r')(?!\w)',
    re.IGNORECASE,
)
_HASHTAG_RE = re.compile(HASHTAG_PATTERN, re.UNICODE)
_MENTION_RE = re.compile(MENTION_PATTERN, re.UNICODE)
_TEXT_TOKEN_RE = re.compile(
    r'(?<![\w#])#(?P<hash_name>\w{1,64})(?!\w)|(?<![\w@])@(?P<mention_name>[\w+-]+(?:\.[\w+-]+)*)',
    re.UNICODE,
)


def normalize_newlines(text):
    return (text or '').replace('\r\n', '\n').replace('\r', '\n')


def has_profanity(text):
    return bool(text) and bool(_BAD_WORD_RE.search(text))


def message_validation_error(text, *, allow_empty=False, empty_label='Message'):
    cleaned = (text or '').strip()
    if not cleaned and not allow_empty:
        return f'{empty_label} cannot be empty!'
    if has_profanity(cleaned):
        return 'Please avoid offensive words.'
    return None


def extract_hashtags(text):
    return list(dict.fromkeys(match.group(1).lower() for match in _HASHTAG_RE.finditer(text or '')))


def extract_mention_usernames(text):
    return list(dict.fromkeys(match.group(1) for match in _MENTION_RE.finditer(text or '')))


def _mentioned_users_for(text):
    usernames = extract_mention_usernames(text)
    return User.objects.filter(
        username__in=usernames,
        is_active=True,
        banned=False,
    )


def _hashtags_for(text):
    tag_names = extract_hashtags(text)
    return [Hashtag.objects.get_or_create(name=name)[0] for name in tag_names]


def sync_message_tags_and_mentions(message):
    message.hashtags.set(_hashtags_for(message.text))
    message.mentions.set(_mentioned_users_for(message.text))


def sync_reply_tags_and_mentions(reply):
    reply.hashtags.set(_hashtags_for(reply.text))
    reply.mentions.set(_mentioned_users_for(reply.text))


def cleanup_unused_hashtags():
    Hashtag.objects.filter(messages__isnull=True, replies__isnull=True).delete()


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


def format_post_text(value):
    if value is None:
        return ''
    text = str(value)
    parts = []
    last_end = 0
    for match in _TEXT_TOKEN_RE.finditer(text):
        before = escape(text[last_end:match.start()]).replace('\n', '<br>')
        parts.append(str(before))
        if match.group('hash_name') is not None:
            tag = match.group('hash_name')
            href = reverse('view_hashtag', kwargs={'tag': tag.lower()})
            parts.append(str(format_html('<a href="{}" class="hashtag">#{}</a>', href, tag)))
        else:
            username = match.group('mention_name')
            href = reverse('profile', kwargs={'username': username})
            parts.append(str(format_html('<a href="{}" class="mention">@{}</a>', href, username)))
        last_end = match.end()
    remainder = escape(text[last_end:]).replace('\n', '<br>')
    parts.append(str(remainder))
    return mark_safe(''.join(parts))


def _iso_or_none(value):
    return value.isoformat() if value else None


def serialize_shared_post(pm, viewer=None):
    if pm.deleted or not pm.shared_message_id:
        return None
    shared = pm.shared_message
    if shared is None:
        return {'id': pm.shared_message_id, 'available': False}
    visible = True
    if viewer is not None:
        visible = visible_messages_for(viewer).filter(pk=shared.pk).exists()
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


def serialize_private_message(pm, viewer=None):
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
        shared_post = serialize_shared_post(pm, viewer=viewer)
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


def blocked_peer_ids(user):
    if not user or not getattr(user, 'is_authenticated', False):
        return set()
    pairs = Block.objects.filter(
        Q(blocker_id=user.pk) | Q(blocked_id=user.pk)
    ).values_list('blocker_id', 'blocked_id')
    return {d if b == user.pk else b for b, d in pairs}


def is_blocked_between(user_a, user_b):
    if not user_a or not user_b:
        return False
    return user_b.pk in blocked_peer_ids(user_a)


def muted_peer_ids(user):
    if not user or not getattr(user, 'is_authenticated', False):
        return set()
    return set(Mute.objects.filter(muter=user).values_list('muted_id', flat=True))


def is_muted(muter, muted):
    if not muter or not muted or not getattr(muter, 'is_authenticated', False):
        return False
    return muted.pk in muted_peer_ids(muter)


def conversation_muted_ids(user):
    if not user or not getattr(user, 'is_authenticated', False):
        return set()
    return set(ConversationMute.objects.filter(user=user).values_list('other_id', flat=True))


def conversation_pinned_ids(user):
    if not user or not getattr(user, 'is_authenticated', False):
        return set()
    return set(ConversationPin.objects.filter(user=user).values_list('other_id', flat=True))


def visible_like_queryset(likes_through, viewer, **filters):
    queryset = likes_through.objects.filter(
        user__is_active=True,
        user__banned=False,
        **filters,
    )
    if viewer and getattr(viewer, 'is_authenticated', False):
        blocked_ids = blocked_peer_ids(viewer)
        if blocked_ids:
            queryset = queryset.exclude(user_id__in=blocked_ids)
    return queryset


def visible_like_count(liked_by, viewer):
    return visible_follow_users(liked_by.all(), viewer).count()


def _annotate_reply_state(queryset, user):
    likes_through = Reply._meta.get_field('liked_by').remote_field.through
    likes_subquery = Subquery(
        visible_like_queryset(likes_through, user, reply_id=OuterRef('pk'))
        .values('reply_id')
        .annotate(cnt=Count('pk'))
        .values('cnt')[:1],
        output_field=IntegerField(),
    )
    queryset = queryset.annotate(
        likes_count=Coalesce(likes_subquery, 0, output_field=IntegerField()),
    )
    if user and getattr(user, 'is_authenticated', False):
        queryset = queryset.annotate(
            is_liked=Exists(
                likes_through.objects.filter(reply_id=OuterRef('pk'), user_id=user.pk)
            ),
        )
    else:
        queryset = queryset.annotate(is_liked=Value(False))
    return queryset


def visible_replies_queryset(user):
    queryset = Reply.objects.select_related('author', 'parent', 'parent__author').prefetch_related(
        'images',
    ).filter(
        author__is_active=True,
        author__banned=False,
    )
    if user and getattr(user, 'is_authenticated', False):
        blocked_ids = blocked_peer_ids(user)
        if blocked_ids:
            queryset = queryset.exclude(author_id__in=blocked_ids)
    return _annotate_reply_state(queryset, user)


def _base_message_queryset(user=None):
    return Message.objects.select_related(
        'author',
        'quoted_message',
        'quoted_message__author',
    ).prefetch_related(
        'images',
        'quoted_message__images',
        Prefetch('replies', queryset=visible_replies_queryset(user)),
    )


def _annotate_message_state(queryset, user):
    likes_through = Message._meta.get_field('liked_by').remote_field.through
    likes_subquery = Subquery(
        visible_like_queryset(likes_through, user, message_id=OuterRef('pk'))
        .values('message_id')
        .annotate(cnt=Count('pk'))
        .values('cnt')[:1],
        output_field=IntegerField(),
    )
    queryset = queryset.annotate(
        likes_count=Coalesce(likes_subquery, 0, output_field=IntegerField()),
    )
    if user and user.is_authenticated:
        fav_through = User._meta.get_field('favorite_messages').remote_field.through
        mentions_through = Message._meta.get_field('mentions').remote_field.through
        queryset = queryset.annotate(
            is_liked=Exists(
                likes_through.objects.filter(message_id=OuterRef('pk'), user_id=user.pk)
            ),
            is_favorited=Exists(
                fav_through.objects.filter(user_id=user.pk, message_id=OuterRef('pk'))
            ),
            mentions_me=Exists(
                mentions_through.objects.filter(message_id=OuterRef('pk'), user_id=user.pk)
            ),
        )
    else:
        queryset = queryset.annotate(
            is_liked=Value(False),
            is_favorited=Value(False),
            mentions_me=Value(False),
        )
    return queryset


def visible_messages_for(user, *, hide_muted=False):
    queryset = _base_message_queryset(user).filter(author__is_active=True, author__banned=False)
    if user and user.is_authenticated:
        queryset = queryset.exclude(hidden_from=user)
        blocked_ids = blocked_peer_ids(user)
        if blocked_ids:
            queryset = queryset.exclude(author_id__in=blocked_ids)
        if hide_muted:
            muted_ids = muted_peer_ids(user)
            if muted_ids:
                queryset = queryset.exclude(author_id__in=muted_ids)
    return _annotate_message_state(queryset, user)


def feed_messages_for(user):
    return visible_messages_for(user, hide_muted=True)


def attach_reply_threads(messages):
    for post in messages:
        replies = list(post.replies.all())
        visible_ids = {reply.pk for reply in replies}
        children_map = {}
        top = []
        for reply in replies:
            if reply.parent_id and reply.parent_id in visible_ids:
                children_map.setdefault(reply.parent_id, []).append(reply)
            else:
                top.append(reply)
        for reply in top:
            reply.child_replies = children_map.get(reply.pk, [])
        post.thread_replies = top
        post.visible_reply_count = len(replies)
    return messages


def attach_quoted_embeds(messages, user):
    posts = list(messages)
    quoted_ids = [
        post.quoted_message_id
        for post in posts
        if post.is_quote and post.quoted_message_id
    ]
    visible = {}
    if quoted_ids:
        visible = {
            item.pk: item
            for item in visible_messages_for(user).filter(pk__in=quoted_ids)
        }
    for post in posts:
        if post.is_quote:
            post.quoted_embed = visible.get(post.quoted_message_id)
        else:
            post.quoted_embed = None
        post.is_pinned = bool(
            user
            and getattr(user, 'is_authenticated', False)
            and user.pinned_message_id == post.pk
        )
    return posts


def quote_target_for(message):
    if message.is_quote and message.quoted_message_id:
        return message.quoted_message
    return message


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


def visible_notifications_for(user):
    if not user or not getattr(user, 'is_authenticated', False):
        return Notification.objects.none()
    queryset = Notification.objects.filter(recipient=user).select_related(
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
    visible_ids = visible_messages_for(user).values('pk')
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
    return visible_notifications_for(user).filter(read=False).count()


def visible_follow_users(queryset, viewer):
    queryset = queryset.filter(is_active=True, banned=False)
    if viewer and getattr(viewer, 'is_authenticated', False):
        blocked_ids = blocked_peer_ids(viewer)
        if blocked_ids:
            queryset = queryset.exclude(pk__in=blocked_ids)
    return queryset.order_by('username')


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


def safe_back_url(request, fallback='home'):
    candidate = (
        request.POST.get('next')
        or request.GET.get('next')
        or request.META.get('HTTP_REFERER')
    )
    if candidate and url_has_allowed_host_and_scheme(
        candidate,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ) and urlsplit(candidate).path != request.path:
        return candidate
    if fallback.startswith('/'):
        return fallback
    return reverse(fallback)


def redirect_back(request, fallback='home'):
    return redirect(safe_back_url(request, fallback=fallback))


def paginate_queryset(request, queryset, per_page):
    paginator = Paginator(queryset, per_page)
    return paginator.get_page(request.GET.get('page'))


def active_community_users(exclude_user=None):
    queryset = User.objects.filter(is_active=True, banned=False)
    if exclude_user is not None and exclude_user.is_authenticated:
        queryset = queryset.exclude(pk=exclude_user.pk)
        blocked_ids = blocked_peer_ids(exclude_user)
        if blocked_ids:
            queryset = queryset.exclude(pk__in=blocked_ids)
    return queryset


def community_user_or_none(username):
    if not username:
        return None
    return User.objects.filter(username=username, is_active=True, banned=False).first()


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
        if staff or visible_messages_for(user).filter(pk=message_image.message_id).exists():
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
            and visible_messages_for(user).filter(pk=reply.message_id).exists()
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
