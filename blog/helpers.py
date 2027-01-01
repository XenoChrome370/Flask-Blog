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
from .models import Block, Hashtag, Message, Notification, PrivateMessage, Reply, User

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


def can_notify(recipient, actor, message=None):
    if not recipient or not actor or recipient.pk == actor.pk:
        return False
    if recipient.banned or not recipient.is_active or actor.banned or not actor.is_active:
        return False
    if is_blocked_between(recipient, actor):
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
    if not can_notify(recipient, actor, message=message):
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
    if notify_author:
        notify(
            recipient=post.author,
            actor=reply.author,
            kind=Notification.KIND_REPLY,
            message=post,
            reply=reply,
        )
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


def serialize_private_message(pm):
    deleted = bool(pm.deleted)
    if deleted:
        message = ''
        images = []
        edited_at = None
    else:
        message = pm.text
        images = [image.image.url for image in pm.images.all()]
        edited_at = _iso_or_none(pm.edited_at)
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


def visible_replies_queryset(user):
    queryset = Reply.objects.select_related('author').filter(
        author__is_active=True,
        author__banned=False,
    )
    if user and getattr(user, 'is_authenticated', False):
        blocked_ids = blocked_peer_ids(user)
        if blocked_ids:
            queryset = queryset.exclude(author_id__in=blocked_ids)
    return queryset


def _base_message_queryset(user=None):
    return Message.objects.select_related('author').prefetch_related(
        'images',
        Prefetch('replies', queryset=visible_replies_queryset(user)),
    )


def _annotate_message_state(queryset, user):
    likes_through = Message._meta.get_field('liked_by').remote_field.through
    likes_subquery = Subquery(
        likes_through.objects.filter(message_id=OuterRef('pk'))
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


def visible_messages_for(user):
    queryset = _base_message_queryset(user).filter(author__is_active=True, author__banned=False)
    if user and user.is_authenticated:
        queryset = queryset.exclude(hidden_from=user)
        blocked_ids = blocked_peer_ids(user)
        if blocked_ids:
            queryset = queryset.exclude(author_id__in=blocked_ids)
    return _annotate_message_state(queryset, user)


def private_message_queryset():
    return PrivateMessage.objects.select_related('sender', 'receiver').prefetch_related('images')


def unread_count_for(user):
    if not user or not getattr(user, 'is_authenticated', False):
        return 0
    queryset = PrivateMessage.objects.filter(receiver=user, read=False)
    blocked_ids = blocked_peer_ids(user)
    if blocked_ids:
        queryset = queryset.exclude(sender_id__in=blocked_ids)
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
    queryset = private_message_queryset().filter(Q(sender=user) | Q(receiver=user))
    blocked_ids = blocked_peer_ids(user)
    if blocked_ids:
        queryset = queryset.exclude(sender_id__in=blocked_ids).exclude(receiver_id__in=blocked_ids)
    return queryset


def thread_queryset(user, other):
    return visible_private_messages(user).filter(
        Q(sender=user, receiver=other) | Q(sender=other, receiver=user)
    ).order_by('id')


def conversations_for(user):
    base = PrivateMessage.objects.filter(Q(sender=user) | Q(receiver=user))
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
        })
    result.sort(key=lambda item: item['sort_id'], reverse=True)
    return result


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
