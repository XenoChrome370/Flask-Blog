from django.contrib import messages
from django.utils.html import escape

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
    }
