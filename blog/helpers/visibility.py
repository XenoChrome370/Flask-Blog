from ._base import *  # noqa: F403
from .cache import _cached_id_set, _request_cache


def blocked_peer_ids(user):
    return _cached_id_set(
        user,
        'blocked',
        lambda: {
            d if b == user.pk else b
            for b, d in Block.objects.filter(
                Q(blocker_id=user.pk) | Q(blocked_id=user.pk)
            ).values_list('blocker_id', 'blocked_id')
        },
    )

def is_blocked_between(user_a, user_b):
    if not user_a or not user_b or not getattr(user_a, 'pk', None) or not getattr(user_b, 'pk', None):
        return False
    cache = _request_cache.get()
    if cache is not None and getattr(user_a, 'is_authenticated', False):
        return user_b.pk in blocked_peer_ids(user_a)
    return Block.objects.filter(
        Q(blocker_id=user_a.pk, blocked_id=user_b.pk) | Q(blocker_id=user_b.pk, blocked_id=user_a.pk)
    ).exists()

def muted_peer_ids(user):
    return _cached_id_set(
        user,
        'muted',
        lambda: set(Mute.objects.filter(muter=user).values_list('muted_id', flat=True)),
    )

def is_muted(muter, muted):
    if not muter or not muted or not getattr(muter, 'is_authenticated', False):
        return False
    return muted.pk in muted_peer_ids(muter)

def conversation_muted_ids(user):
    return _cached_id_set(
        user,
        'conversation_muted',
        lambda: set(ConversationMute.objects.filter(user=user).values_list('other_id', flat=True)),
    )

def conversation_pinned_ids(user):
    return _cached_id_set(
        user,
        'conversation_pinned',
        lambda: set(ConversationPin.objects.filter(user=user).values_list('other_id', flat=True)),
    )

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

def visible_message_queryset(user, *, hide_muted=False):
    queryset = Message.objects.filter(author__is_active=True, author__banned=False)
    if user and getattr(user, 'is_authenticated', False):
        queryset = queryset.exclude(hidden_from=user)
        blocked_ids = blocked_peer_ids(user)
        if blocked_ids:
            queryset = queryset.exclude(author_id__in=blocked_ids)
        if hide_muted:
            muted_ids = muted_peer_ids(user)
            if muted_ids:
                queryset = queryset.exclude(author_id__in=muted_ids)
    return queryset

def message_is_visible(user, pk, *, hide_muted=False):
    if not pk:
        return False
    return visible_message_queryset(user, hide_muted=hide_muted).filter(pk=pk).exists()

def visible_messages_for(user, *, hide_muted=False):
    queryset = _base_message_queryset(user).filter(pk__in=visible_message_queryset(user, hide_muted=hide_muted).values('pk'))
    return _annotate_message_state(queryset, user)

def visible_quoted_messages_for(user):
    return visible_message_queryset(user).select_related('author').prefetch_related('images')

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
            for item in visible_quoted_messages_for(user).filter(pk__in=quoted_ids)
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

def visible_follow_users(queryset, viewer):
    queryset = queryset.filter(is_active=True, banned=False)
    if viewer and getattr(viewer, 'is_authenticated', False):
        blocked_ids = blocked_peer_ids(viewer)
        if blocked_ids:
            queryset = queryset.exclude(pk__in=blocked_ids)
    return queryset.order_by('username')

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

def resolve_message_receiver(user, username):
    username = (username or '').strip()
    if not username:
        return None, 'user not found', 404
    if user and username == user.username:
        return None, 'cannot send message to yourself', 400
    receiver = community_user_or_none(username)
    if receiver is None:
        return None, 'user not found', 404
    if user and is_blocked_between(user, receiver):
        return None, 'cannot message this user', 403
    return receiver, None, None

