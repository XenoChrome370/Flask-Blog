import os
import uuid
from types import SimpleNamespace

from django.conf import settings
from django.contrib import messages
from django.utils.html import escape

from .models import Message, PrivateMessage, User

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


def ensure_upload_folder():
    os.makedirs(settings.MEDIA_ROOT, exist_ok=True)
    return settings.MEDIA_ROOT


def save_uploaded_file(uploaded, filename=None):
    ensure_upload_folder()
    if filename is None:
        extension = uploaded.name.rsplit('.', 1)[1].lower()
        filename = f'{uuid.uuid4()}.{extension}'
    path = os.path.join(settings.MEDIA_ROOT, filename)
    with open(path, 'wb') as dest:
        for chunk in uploaded.chunks():
            dest.write(chunk)
    return filename


def delete_upload(filename):
    if not filename:
        return
    path = os.path.join(settings.MEDIA_ROOT, filename)
    if os.path.exists(path):
        try:
            os.remove(path)
        except OSError:
            pass


def check_message(request, message):
    if any(token in message for token in GHAST):
        messages.error(request, 'Ghast detected!')
        return False
    if any(word in message for word in BAD_WORDS):
        messages.error(request, 'Bad words detected!')
        return False
    if message.strip() == '':
        messages.error(request, 'Message cannot be empty!')
        return False
    return True


def normalize_newlines(text):
    return (text or '').replace('\r\n', '\n').replace('\r', '\n')


def profile_image_url(username, profile_picture=''):
    ensure_upload_folder()
    if profile_picture:
        path = os.path.join(settings.MEDIA_ROOT, profile_picture)
        if os.path.exists(path):
            return f'/uploads/{profile_picture}'
    for ext in ('png', 'jpg', 'jpeg', 'gif'):
        candidate = f'{username}.{ext}'
        if os.path.exists(os.path.join(settings.MEDIA_ROOT, candidate)):
            return f'/uploads/{candidate}'
    return None


def user_namespace(user):
    followers = [u.username for u in user.follower_users.all()]
    following = [u.username for u in user.following.all()]
    favorites = list(user.favorite_messages.values_list('id', flat=True))
    return SimpleNamespace(
        username=user.username,
        bio=user.bio,
        profile_picture=user.profile_picture,
        banned=user.banned,
        followers=followers,
        following=following,
        favorites=favorites,
    )


def build_users_map():
    users = (
        User.objects.all()
        .prefetch_related('follower_users', 'following', 'favorite_messages')
        .order_by('username')
    )
    return {user.username: user_namespace(user) for user in users}


def serialize_reply(reply, index):
    author = reply.author.username if reply.author_id else ''
    display = f'{author}: {reply.text}' if author else reply.text
    return SimpleNamespace(
        id=reply.id,
        index=index,
        author=author,
        text=reply.text,
        display=display,
    )


def serialize_message(msg):
    replies = [serialize_reply(reply, index) for index, reply in enumerate(msg.replies.all())]
    liked_by = [user.username for user in msg.liked_by.all()]
    return SimpleNamespace(
        id=msg.id,
        index=msg.id,
        username=msg.author.username,
        message=msg.text,
        sender=msg.author.username,
        timestamp=msg.timestamp,
        image_filenames=list(msg.image_filenames or []),
        replies=replies,
        liked_by=liked_by,
        likes=len(liked_by),
        hidden_from=[user.username for user in msg.hidden_from.all()],
    )


def message_queryset():
    return Message.objects.select_related('author').prefetch_related(
        'liked_by',
        'hidden_from',
        'replies__author',
    )


def serialize_private_message(pm):
    hidden = [user.username for user in pm.hidden_from.all()]
    return {
        'id': pm.id,
        'sender': pm.sender.username,
        'receiver': pm.receiver.username,
        'message': pm.text,
        'images': list(pm.images or []),
        'read': pm.read,
        'hidden_from': hidden,
    }


def private_message_queryset():
    return PrivateMessage.objects.select_related('sender', 'receiver').prefetch_related('hidden_from')


def unread_count_for(user):
    if not user or not getattr(user, 'is_authenticated', False):
        return 0
    return PrivateMessage.objects.filter(receiver=user, read=False).count()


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
