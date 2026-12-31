import re
from urllib.parse import urlsplit

from django.core.paginator import Paginator
from django.db.models import Count, Exists, IntegerField, Max, OuterRef, Q, Subquery, Value
from django.db.models.functions import Coalesce
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.html import escape, format_html
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.safestring import mark_safe

from .constants import HASHTAG_PATTERN, MENTION_PATTERN
from .models import Block, Hashtag, Message, PrivateMessage, User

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


def sync_message_tags_and_mentions(message):
    tag_names = extract_hashtags(message.text)
    tags = [Hashtag.objects.get_or_create(name=name)[0] for name in tag_names]
    message.hashtags.set(tags)
    usernames = extract_mention_usernames(message.text)
    users = User.objects.filter(
        username__in=usernames,
        is_active=True,
        banned=False,
    )
    message.mentions.set(users)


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


def _base_message_queryset():
    return Message.objects.select_related('author').prefetch_related(
        'images',
        'replies__author',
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
    queryset = _base_message_queryset().filter(author__is_active=True, author__banned=False)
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
