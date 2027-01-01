import re
from contextvars import ContextVar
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

from ..constants import HASHTAG_PATTERN, MENTION_PATTERN
from ..models import (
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
_request_cache = ContextVar('blog_request_cache', default=None)

