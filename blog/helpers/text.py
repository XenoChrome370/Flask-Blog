from ._base import *  # noqa: F403
from ._base import _BAD_WORD_RE, _HASHTAG_RE, _MENTION_RE, _TEXT_TOKEN_RE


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

