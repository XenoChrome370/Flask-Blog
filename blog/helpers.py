from django.contrib import messages
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.html import escape
from django.utils.http import url_has_allowed_host_and_scheme

from .models import Message, PrivateMessage

ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif'}

BAD_WORDS = [
    'arse', 'arsehead', 'arsehole', 'ass', 'asshole', 'bastard', 'bitch',
    'bloody', 'bollocks', 'brotherfucker', 'bugger', 'bullshit',
    'child-fucker', 'cock', 'cocksucker', 'crap', 'cunt', 'dammit', 'damn',
    'damned', 'dick', 'dick-head', 'dickhead', 'dumb-ass', 'dumbass', 'dyke',
    'fag', 'faggot', 'father-fucker', 'fatherfucker', 'fuck', 'fucked',
    'fucker', 'fucking', 'goddammit', 'goddamn', 'Goddamn', 'goddamned',
    'goddamnit', 'godsdamn', 'horseshit', 'jackarse', 'jack-ass', 'jackass',
    'kike', 'mental', 'mother-fucker', 'motherfucker', 'nigga', 'nigra',
    'pigfucker', 'piss', 'prick', 'pussy', 'shit', 'shite', 'sisterfuck',
    'sisterfucker', 'slut', 'spastic', 'tranny', 'twat', 'wanker',
]
GHAST = ['<p>', '<a>', '</a>', '</p>']


def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


def message_validation_error(text):
    if any(token in text for token in GHAST):
        return 'Ghast detected!'
    if any(word in text for word in BAD_WORDS):
        return 'Bad words detected!'
    if text.strip() == '':
        return 'Message cannot be empty!'
    return None


def check_message(request, message):
    error = message_validation_error(message)
    if error:
        messages.error(request, error)
        return False
    return True


def normalize_newlines(text):
    return (text or '').replace('\r\n', '\n').replace('\r', '\n')


def message_queryset():
    return Message.objects.select_related('author').prefetch_related(
        'liked_by',
        'hidden_from',
        'images',
        'replies__author',
        'favorited_by',
    )


def private_message_queryset():
    return PrivateMessage.objects.select_related('sender', 'receiver').prefetch_related(
        'hidden_from',
        'images',
    )


def unread_count_for(user):
    if not user or not getattr(user, 'is_authenticated', False):
        return 0
    return (
        PrivateMessage.objects.filter(receiver=user, read=False)
        .exclude(hidden_from=user)
        .count()
    )


def highlight_hashtags(text):
    import re
    from django.urls import reverse

    def replace_hashtag(match):
        hashtag = match.group(0)
        tag = hashtag[1:]
        href = reverse('view_hashtag', kwargs={'tag': tag})
        return f'<a href="{href}" class="hashtag">{hashtag}</a>'

    return re.sub(r'#\w+', replace_hashtag, text)


def nl2br_html(value):
    if value is None:
        return ''
    return escape(str(value)).replace('\n', '<br>')


def serialize_private_message(pm):
    return {
        'id': pm.id,
        'sender': pm.sender.username,
        'receiver': pm.receiver.username,
        'message': pm.text,
        'images': [image.image.url for image in pm.images.all()],
        'read': pm.read,
        'created_at': pm.created_at.isoformat(),
    }


def visible_private_messages(user):
    from django.db.models import Q

    return (
        private_message_queryset()
        .filter(Q(sender=user) | Q(receiver=user))
        .exclude(hidden_from=user)
    )


def thread_queryset(user, other):
    from django.db.models import Q

    return visible_private_messages(user).filter(
        Q(sender=user, receiver=other) | Q(sender=other, receiver=user)
    ).order_by('id')


def conversations_for(user):
    conversations = {}
    for pm in visible_private_messages(user).order_by('id'):
        other = pm.receiver if pm.sender_id == user.id else pm.sender
        entry = conversations.get(other.pk)
        if entry is None:
            entry = {
                'user': other,
                'last_message': pm,
                'unread_count': 0,
            }
            conversations[other.pk] = entry
        entry['last_message'] = pm
        if pm.receiver_id == user.id and not pm.read:
            entry['unread_count'] += 1
    return sorted(
        conversations.values(),
        key=lambda item: item['last_message'].id,
        reverse=True,
    )


def mark_thread_read(user, other):
    PrivateMessage.objects.filter(
        sender=other,
        receiver=user,
        read=False,
    ).exclude(hidden_from=user).update(read=True)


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
    ):
        return candidate
    if fallback.startswith('/'):
        return fallback
    return reverse(fallback)


def redirect_back(request, fallback='home'):
    return redirect(safe_back_url(request, fallback=fallback))
