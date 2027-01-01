import json
import logging
import mimetypes
from datetime import timedelta
from urllib.parse import urlencode

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, logout, update_session_auth_hash
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.contrib.staticfiles.storage import staticfiles_storage
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, Q
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils._os import safe_join
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_http_methods, require_POST

from .constants import PRIVATE_MESSAGE_MAX_LENGTH
from .forms import (
    DeleteAccountForm,
    EditMessageForm,
    EditReplyForm,
    LoginForm,
    MessageForm,
    NotificationPreferenceForm,
    PrivateMessageForm,
    ProfileForm,
    QuoteForm,
    ReplyForm,
    ReportForm,
    SharePostForm,
    SignUpForm,
    StyledPasswordResetForm,
    StyledSetPasswordForm,
    UserPasswordChangeForm,
)
from .helpers import (
    active_community_users,
    attach_quoted_embeds,
    cleanup_unused_hashtags,
    clear_notifications,
    conversation_muted_ids,
    conversation_pinned_ids,
    conversations_for,
    blocked_peer_ids,
    community_user_or_none,
    feed_messages_for,
    is_blocked_between,
    is_muted,
    mark_thread_read,
    media_access_for,
    normalize_newlines,
    notify,
    notify_post_mentions,
    notify_reply_activity,
    paginate_queryset,
    quote_target_for,
    redirect_back,
    safe_back_url,
    search_private_messages,
    serialize_private_message,
    sync_message_tags_and_mentions,
    sync_reply_tags_and_mentions,
    thread_queryset,
    visible_follow_users,
    visible_like_count,
    visible_messages_for,
    visible_notifications_for,
    visible_replies_queryset,
)
from .models import (
    Block,
    ConversationMute,
    ConversationPin,
    Message,
    MessageImage,
    Mute,
    Notification,
    PrivateMessage,
    PrivateMessageImage,
    Reply,
    ReplyImage,
    Report,
    User,
    schedule_file_deletion,
    delete_stored_file,
)
from .ratelimit import is_rate_limited, ratelimit, too_many_response
from .uploads import normalize_image_list

logger = logging.getLogger(__name__)

VIEW_METHODS = ['GET', 'HEAD', 'POST']
PM_SEARCH_MAX_LENGTH = 100


class ThrottledPasswordResetView(auth_views.PasswordResetView):
    form_class = StyledPasswordResetForm
    email_template_name = 'registration/password_reset_email.txt'

    def post(self, request, *args, **kwargs):
        if is_rate_limited(request, 'password_reset'):
            return too_many_response(settings.RATE_LIMITS['password_reset'][1])
        return super().post(request, *args, **kwargs)


class ThrottledPasswordResetConfirmView(auth_views.PasswordResetConfirmView):
    form_class = StyledSetPasswordForm


def _permanent_login(request, user):
    login(request, user)
    request.session.set_expiry(settings.SESSION_COOKIE_AGE)


def _flash_form_errors(request, form):
    seen = set()
    for errors in form.errors.values():
        for error in errors:
            text = str(error)
            if text not in seen:
                seen.add(text)
                messages.error(request, text)


def _safe_login_redirect(request):
    candidate = request.POST.get('next') or request.GET.get('next')
    if candidate and url_has_allowed_host_and_scheme(
        candidate,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return redirect(candidate)
    return redirect('home')


def _save_new_images(image_model, fk_name, parent, normalized_images, saved_files):
    for cf in normalized_images:
        obj = image_model(**{fk_name: parent})
        obj.image.save(cf.name, cf, save=False)
        saved_files.append((obj.image.storage, obj.image.name))
        obj.save(force_insert=True)


def _cleanup_saved_files(saved_files):
    for storage, name in saved_files:
        delete_stored_file(storage, name)


def _create_message_with_images(author, text, hidden_users, image_files, quoted_message=None):
    saved_files = []
    try:
        with transaction.atomic():
            msg = Message.objects.create(
                author=author,
                text=text,
                is_quote=quoted_message is not None,
                quoted_message=quoted_message,
            )
            if hidden_users:
                msg.hidden_from.set(hidden_users)
            _save_new_images(MessageImage, 'message', msg, image_files, saved_files)
            sync_message_tags_and_mentions(msg)
            notify_post_mentions(msg)
            if quoted_message is not None:
                notify(
                    recipient=quoted_message.author,
                    actor=author,
                    kind=Notification.KIND_QUOTE,
                    message=msg,
                )
        return msg
    except Exception:
        _cleanup_saved_files(saved_files)
        raise


def _create_private_message(sender, receiver, text, image_files, shared_message=None):
    saved_files = []
    try:
        with transaction.atomic():
            pm = PrivateMessage.objects.create(
                sender=sender,
                receiver=receiver,
                text=text,
                read=False,
                shared_message=shared_message,
            )
            _save_new_images(
                PrivateMessageImage,
                'private_message',
                pm,
                image_files,
                saved_files,
            )
        return pm
    except Exception:
        _cleanup_saved_files(saved_files)
        raise


def _prepare_posts(posts, user):
    from .helpers import attach_reply_threads
    attach_quoted_embeds(posts, user)
    attach_reply_threads(posts)
    return posts


def _visible_follow_count_filter(viewer, relation):
    filt = Q(**{
        f'{relation}__is_active': True,
        f'{relation}__banned': False,
    })
    blocked_ids = blocked_peer_ids(viewer)
    if blocked_ids:
        filt &= ~Q(**{f'{relation}__in': blocked_ids})
    return filt


def _profile_tab(request):
    tab = (request.GET.get('tab') or 'posts').strip().lower()
    return tab if tab in ('posts', 'likes') else 'posts'


def _profile_posts_queryset(viewer, profile_user, tab):
    if tab == 'likes':
        return visible_messages_for(viewer).filter(liked_by=profile_user).order_by('-timestamp', '-id')
    return visible_messages_for(viewer).filter(author=profile_user).order_by('-timestamp', '-id')


def _pinned_post_for(viewer, profile_user, tab):
    if tab != 'posts' or not profile_user.pinned_message_id:
        return None
    return visible_messages_for(viewer).filter(
        pk=profile_user.pinned_message_id,
        author=profile_user,
    ).first()


def _visible_reply(user, pk):
    reply_obj = visible_replies_queryset(user).select_related('message', 'author').filter(pk=pk).first()
    if reply_obj is None:
        return None
    if not visible_messages_for(user).filter(pk=reply_obj.message_id).exists():
        return None
    return reply_obj


def _resolve_reply_parent(post, parent_id, user):
    if not parent_id:
        return None
    parent = _visible_reply(user, parent_id)
    if parent is None or parent.message_id != post.pk:
        return False
    if parent.parent_id:
        ancestor = _visible_reply(user, parent.parent_id)
        return ancestor if ancestor is not None else parent
    return parent


@login_required
def home(request):
    feed_filter = request.GET.get('feed', 'all')
    if feed_filter not in ('all', 'following'):
        feed_filter = 'all'
    q = (request.GET.get('q') or '').strip()[:200]

    visible = feed_messages_for(request.user)
    feed = visible.order_by('-timestamp', '-id')
    if feed_filter == 'following':
        feed = feed.filter(Q(author__in=request.user.following.all()) | Q(author=request.user))
    if q:
        feed = feed.filter(text__icontains=q)

    page_obj = paginate_queryset(request, feed, settings.POSTS_PER_PAGE)
    _prepare_posts(page_obj, request.user)
    following_ids = set(request.user.following.values_list('id', flat=True))
    suggested_users = list(
        active_community_users(request.user)
        .exclude(pk__in=following_ids)
        .annotate(follower_count=Count('follower_users', filter=_visible_follow_count_filter(request.user, 'follower_users'), distinct=True))
        .order_by('-follower_count', 'username')[:3]
    )
    trending_tags = list(
        visible.exclude(hashtags__isnull=True)
        .values('hashtags__name')
        .annotate(count=Count('id'))
        .order_by('-count', 'hashtags__name')[:6]
    )
    community_stats = {
        'members': active_community_users().count(),
        'posts': visible.count(),
        'today': visible.filter(timestamp__gte=timezone.now() - timedelta(hours=24)).count(),
    }
    return render(
        request,
        'index.html',
        {
            'messages_list': page_obj,
            'page_obj': page_obj,
            'community_users': list(active_community_users(request.user)),
            'message_form': MessageForm(user=request.user),
            'feed_filter': feed_filter,
            'q': q,
            'suggested_users': suggested_users,
            'trending_tags': trending_tags,
            'community_stats': community_stats,
            'following_ids': following_ids,
        },
    )


@login_required
def post_detail(request, pk):
    msg = get_object_or_404(visible_messages_for(request.user), pk=pk)
    _prepare_posts([msg], request.user)
    return render(
        request,
        'post_detail.html',
        {
            'msg': msg,
            'back_url': safe_back_url(request, fallback='home'),
            'community_users': list(active_community_users(request.user)),
        },
    )


@require_http_methods(VIEW_METHODS)
@ratelimit('signup')
def signup(request):
    if request.user.is_authenticated:
        return redirect('home')
    form = SignUpForm(request.POST if request.method == 'POST' else None)
    if request.method == 'POST' and form.is_valid():
        user = form.save()
        _permanent_login(request, user)
        messages.success(request, 'Sign-up successful! You are now logged in.')
        return redirect('home')
    return render(request, 'signup.html', {'form': form})


@require_http_methods(VIEW_METHODS)
@ratelimit('login', extra_from_post=True)
def login_view(request):
    if request.user.is_authenticated:
        return redirect('home')

    next_value = request.POST.get('next') or request.GET.get('next') or ''
    form = LoginForm(request, data=request.POST if request.method == 'POST' else None)
    if request.method == 'POST' and form.is_valid():
        _permanent_login(request, form.get_user())
        messages.success(request, 'Login successful!')
        return _safe_login_redirect(request)
    return render(request, 'login.html', {'form': form, 'next': next_value})


@require_POST
def logout_view(request):
    logout(request)
    messages.success(request, 'You have been logged out.')
    return redirect('login')


@login_required
def profile(request, username):
    profile_user = get_object_or_404(
        User.objects.filter(is_active=True, banned=False).prefetch_related(
            'follower_users',
            'following',
        ),
        username=username,
    )
    profile_blocked = is_blocked_between(request.user, profile_user)
    tab = _profile_tab(request)
    pinned_post = None
    if profile_blocked:
        posts_qs = Message.objects.none()
    else:
        posts_qs = _profile_posts_queryset(request.user, profile_user, tab)
        pinned_post = _pinned_post_for(request.user, profile_user, tab)
        if pinned_post is not None:
            posts_qs = posts_qs.exclude(pk=pinned_post.pk)
    page_obj = paginate_queryset(request, posts_qs, settings.POSTS_PER_PAGE)
    _prepare_posts(page_obj, request.user)
    if pinned_post is not None:
        _prepare_posts([pinned_post], request.user)

    is_following = (
        not profile_blocked
        and request.user.following.filter(pk=profile_user.pk).exists()
    )
    is_blocked_by_me = Block.objects.filter(
        blocker=request.user,
        blocked=profile_user,
    ).exists()
    is_muted_by_me = is_muted(request.user, profile_user)

    recent_mentions = []
    if request.user.pk == profile_user.pk:
        mention_posts = list(
            feed_messages_for(request.user)
            .filter(Q(mentions=profile_user) | Q(replies__mentions=profile_user))
            .exclude(author=profile_user)
            .distinct()
            .order_by('-timestamp', '-id')[:settings.RECENT_MENTIONS_LIMIT]
        )
        recent_mentions = mention_posts

    followers = list(visible_follow_users(profile_user.follower_users.all(), request.user))
    following = list(visible_follow_users(profile_user.following.all(), request.user))

    return render(
        request,
        'profile.html',
        {
            'profile_user': profile_user,
            'posts': page_obj,
            'page_obj': page_obj,
            'recent_mentions': recent_mentions,
            'followers': followers,
            'following_users': following,
            'is_following': is_following,
            'is_blocked_by_me': is_blocked_by_me,
            'is_muted_by_me': is_muted_by_me,
            'profile_blocked': profile_blocked,
            'profile_tab': tab,
            'pinned_post': pinned_post,
            'reply_form': ReplyForm(),
            'report_form': ReportForm(),
            'community_users': list(active_community_users(request.user)),
        },
    )


@login_required
def view_hashtag(request, tag):
    tag_lower = tag.lower()
    reply_post_ids = (
        visible_replies_queryset(request.user)
        .filter(hashtags__name=tag_lower)
        .values('message_id')
    )
    posts_qs = (
        feed_messages_for(request.user)
        .filter(Q(hashtags__name=tag_lower) | Q(pk__in=reply_post_ids))
        .order_by('-timestamp', '-id')
    )
    page_obj = paginate_queryset(request, posts_qs, settings.POSTS_PER_PAGE)
    _prepare_posts(page_obj, request.user)
    return render(
        request,
        'hashtag.html',
        {
            'tag': tag_lower,
            'posts': page_obj,
            'page_obj': page_obj,
            'reply_form': ReplyForm(),
            'community_users': list(active_community_users(request.user)),
        },
    )


@login_required
@require_http_methods(VIEW_METHODS)
@ratelimit('login')
def change_password(request):
    form = UserPasswordChangeForm(
        request.user,
        request.POST if request.method == 'POST' else None,
    )
    if request.method == 'POST' and form.is_valid():
        user = form.save()
        update_session_auth_hash(request, user)
        messages.success(request, 'Password changed successfully!')
        return redirect('home')
    return render(request, 'change_password.html', {'form': form})


def _inbox_context(request, other=None, thread=None, has_older=False, next_before_id=None):
    q = (request.GET.get('q') or '').strip()[:PM_SEARCH_MAX_LENGTH]
    search_results = search_private_messages(request.user, q) if q else []
    thread_items = list(thread) if thread is not None else []
    for pm in thread_items:
        pm.shared_post = None
        if not pm.deleted and pm.shared_message_id:
            from .helpers import serialize_shared_post
            pm.shared_post = serialize_shared_post(pm, viewer=request.user)
    return {
        'conversations': conversations_for(request.user),
        'community_users': list(active_community_users(exclude_user=request.user)),
        'active_user': other,
        'thread': thread_items,
        'has_older': has_older,
        'next_before_id': next_before_id,
        'form': PrivateMessageForm(user=request.user),
        'inbox_q': q,
        'search_results': search_results,
        'conversation_pinned': bool(other and other.pk in conversation_pinned_ids(request.user)),
        'conversation_muted': bool(other and other.pk in conversation_muted_ids(request.user)),
    }


def _handle_private_message_post(request, other=None):
    data = request.POST.copy()
    if other is not None:
        data['receiver'] = other.username
    form = PrivateMessageForm(data=data, files=request.FILES, user=request.user)
    if form.is_valid():
        receiver = form.cleaned_data['receiver']
        try:
            _create_private_message(
                request.user,
                receiver,
                form.cleaned_data['text'],
                form.cleaned_data['images'],
            )
        except Exception:
            logger.exception('Failed to send private message via form')
            messages.error(request, 'Error sending private message. Please try again.')
            if other is not None:
                return redirect('conversation', username=other.username)
            return redirect('private_messages')
        return redirect('conversation', username=receiver.username)

    _flash_form_errors(request, form)
    if other is not None:
        return redirect('conversation', username=other.username)
    return redirect('private_messages')


@login_required
@ensure_csrf_cookie
@require_http_methods(VIEW_METHODS)
@ratelimit('pm')
def private_messages_view(request):
    if request.method == 'POST':
        return _handle_private_message_post(request)
    return render(request, 'private_messages.html', _inbox_context(request))


@login_required
@ensure_csrf_cookie
@require_http_methods(VIEW_METHODS)
@ratelimit('pm')
def conversation_view(request, username):
    if username == request.user.username:
        messages.error(request, 'You cannot send a message to yourself!')
        return redirect('private_messages')
    other = community_user_or_none(username)
    if other is None:
        raise Http404('User not found')
    if is_blocked_between(request.user, other):
        messages.error(request, 'This conversation is unavailable.')
        return redirect('private_messages')
    if request.method == 'POST':
        return _handle_private_message_post(request, other=other)

    mark_thread_read(request.user, other)
    page_size = settings.PM_PAGE_SIZE
    qs = thread_queryset(request.user, other)
    around_raw = request.GET.get('around_id')
    around_id = None
    if around_raw:
        try:
            around_id = int(around_raw)
            if around_id < 1:
                around_id = None
        except (TypeError, ValueError):
            around_id = None
    if around_id:
        target = qs.filter(pk=around_id).first()
        if target is not None:
            thread, has_older, _has_newer = _around_window(qs, target, page_size)
            next_before_id = thread[0].id if has_older and thread else None
            context = _inbox_context(
                request,
                other=other,
                thread=thread,
                has_older=has_older,
                next_before_id=next_before_id,
            )
            context['around_id'] = around_id
            return render(request, 'private_messages.html', context)
    batch = list(qs.order_by('-id')[:page_size + 1])
    has_older = len(batch) > page_size
    thread = list(reversed(batch[:page_size]))
    next_before_id = thread[0].id if has_older and thread else None
    return render(
        request,
        'private_messages.html',
        _inbox_context(
            request,
            other=other,
            thread=thread,
            has_older=has_older,
            next_before_id=next_before_id,
        ),
    )


RECEIPT_IDS_MAX = 200


def _parse_receipt_ids(raw):
    if raw is None:
        return []
    tokens = raw.split(',')
    if not tokens or len(tokens) > RECEIPT_IDS_MAX:
        raise ValueError
    ids = []
    for token in tokens:
        token = token.strip()
        if not token.isdigit():
            raise ValueError
        value = int(token)
        if value < 1:
            raise ValueError
        ids.append(value)
    return ids


def _receipts_payload(qs, user, receipt_ids):
    if not receipt_ids:
        return []
    rows = qs.filter(id__in=receipt_ids, sender=user).order_by('id')
    return [
        {
            'id': row.id,
            'read': row.read,
            'read_at': row.read_at.isoformat() if row.read_at else None,
        }
        for row in rows
    ]


def _around_window(qs, target, page_size):
    older_batch = list(qs.filter(id__lt=target.id).order_by('-id')[:page_size])
    newer_batch = list(qs.filter(id__gt=target.id).order_by('id')[:page_size])
    older_take = min(len(older_batch), page_size // 2)
    newer_take = min(len(newer_batch), page_size - 1 - older_take)
    remaining = page_size - 1 - older_take - newer_take
    if remaining:
        older_take = min(len(older_batch), older_take + remaining)
    items = list(reversed(older_batch[:older_take])) + [target] + newer_batch[:newer_take]
    has_older = len(older_batch) > older_take
    has_newer = len(newer_batch) > newer_take
    return items, has_older, has_newer


def _visible_private_message(user, pk):
    pm = (
        PrivateMessage.objects.select_related('sender', 'receiver')
        .prefetch_related('images')
        .filter(pk=pk)
        .first()
    )
    if pm is None:
        return None
    if user.pk not in (pm.sender_id, pm.receiver_id):
        return None
    return pm


def _conversation_peer(user, pm):
    return pm.receiver if pm.sender_id == user.pk else pm.sender


@require_http_methods(['GET', 'HEAD', 'POST'])
def api_private_messages(request):
    if not request.user.is_authenticated:
        return JsonResponse({'error': 'unauthorized'}, status=401)

    if request.method in ('GET', 'HEAD'):
        other_name = (request.GET.get('with') or '').strip()
        if not other_name:
            return JsonResponse({'error': 'with is required'}, status=400)
        other = User.objects.filter(username=other_name, is_active=True, banned=False).first()
        if other is None:
            return JsonResponse({'error': 'user not found'}, status=404)
        if other.pk == request.user.pk:
            return JsonResponse({'error': 'cannot view self thread'}, status=400)
        if is_blocked_between(request.user, other):
            return JsonResponse({'error': 'conversation unavailable'}, status=403)

        since_raw = request.GET.get('since_id')
        before_raw = request.GET.get('before_id')
        around_raw = request.GET.get('around_id')
        q_present = 'q' in request.GET
        try:
            receipt_ids = _parse_receipt_ids(request.GET.get('receipt_ids'))
        except ValueError:
            return JsonResponse({'error': 'invalid receipt_ids'}, status=400)

        if since_raw is not None and before_raw is not None:
            return JsonResponse({'error': 'since_id and before_id are mutually exclusive'}, status=400)
        if q_present and (since_raw is not None or before_raw is not None or around_raw is not None):
            return JsonResponse(
                {'error': 'q cannot be combined with since_id, before_id, or around_id'},
                status=400,
            )
        if around_raw is not None and (since_raw is not None or before_raw is not None):
            return JsonResponse(
                {'error': 'around_id cannot be combined with since_id, before_id, or q'},
                status=400,
            )

        page_size = settings.PM_PAGE_SIZE
        qs = thread_queryset(request.user, other)
        has_more = False
        extra = {}
        mark_read = False
        if q_present:
            term = (request.GET.get('q') or '').strip()
            if not term or len(term) > PM_SEARCH_MAX_LENGTH:
                return JsonResponse({'error': 'invalid q'}, status=400)
            batch = list(
                qs.filter(deleted=False, text__icontains=term).order_by('-id')[:page_size + 1]
            )
            has_more = len(batch) > page_size
            items = batch[:page_size]
        elif around_raw is not None:
            try:
                around_id = int(around_raw)
                if around_id < 1:
                    raise ValueError
            except (TypeError, ValueError):
                return JsonResponse({'error': 'invalid around_id'}, status=400)
            target = qs.filter(pk=around_id).first()
            if target is None:
                return JsonResponse({'error': 'message not found'}, status=404)
            items, has_older, has_newer = _around_window(qs, target, page_size)
            has_more = has_older
            extra = {'has_older': has_older, 'has_newer': has_newer}
        elif since_raw is not None:
            try:
                since_id = int(since_raw)
                if since_id < 0:
                    raise ValueError
            except (TypeError, ValueError):
                return JsonResponse({'error': 'invalid since_id'}, status=400)
            batch = list(qs.filter(id__gt=since_id).order_by('id')[:page_size + 1])
            has_more = len(batch) > page_size
            items = batch[:page_size]
            mark_read = True
        elif before_raw is not None:
            try:
                before_id = int(before_raw)
                if before_id < 1:
                    raise ValueError
            except (TypeError, ValueError):
                return JsonResponse({'error': 'invalid before_id'}, status=400)
            batch = list(qs.filter(id__lt=before_id).order_by('-id')[:page_size + 1])
            has_more = len(batch) > page_size
            items = list(reversed(batch[:page_size]))
        else:
            batch = list(qs.order_by('-id')[:page_size + 1])
            has_more = len(batch) > page_size
            items = list(reversed(batch[:page_size]))
            mark_read = True

        if mark_read:
            mark_thread_read(request.user, other)

        payload = {
            'results': [serialize_private_message(pm, viewer=request.user) for pm in items],
            'has_more': has_more,
            'receipts': _receipts_payload(qs, request.user, receipt_ids),
        }
        payload.update(extra)
        return JsonResponse(payload)

    if is_rate_limited(request, 'pm'):
        return JsonResponse(
            {'error': 'Too many messages. Please try again later.'},
            status=429,
            headers={'Retry-After': str(settings.RATE_LIMITS['pm'][1])},
        )

    files = []
    if request.content_type and request.content_type.startswith('multipart/form-data'):
        receiver_name = (request.POST.get('receiver') or '').strip()
        text = normalize_newlines(request.POST.get('message') or request.POST.get('text') or '').strip()
        files = request.FILES.getlist('images') or request.FILES.getlist('pm_images')
    else:
        try:
            data = json.loads(request.body.decode('utf-8') or '{}')
        except (json.JSONDecodeError, UnicodeDecodeError):
            return JsonResponse({'error': 'invalid JSON body'}, status=400)
        if not isinstance(data, dict):
            return JsonResponse({'error': 'JSON body must be an object'}, status=400)
        receiver_name = (str(data.get('receiver') or '')).strip()
        text = normalize_newlines(str(data.get('message') or '')).strip()

    if not receiver_name:
        return JsonResponse({'error': 'receiver is required'}, status=400)
    if receiver_name == request.user.username:
        return JsonResponse({'error': 'cannot send message to yourself'}, status=400)
    if len(text) > PRIVATE_MESSAGE_MAX_LENGTH:
        return JsonResponse({'error': 'message is too long'}, status=400)

    receiver = User.objects.filter(username=receiver_name, is_active=True, banned=False).first()
    if receiver is None:
        return JsonResponse({'error': 'user not found'}, status=404)
    if is_blocked_between(request.user, receiver):
        return JsonResponse({'error': 'cannot message this user'}, status=403)

    try:
        normalized_files = normalize_image_list(
            files,
            max_images=settings.MAX_IMAGES_PER_PM,
        )
    except ValidationError as exc:
        return JsonResponse({'error': '; '.join(exc.messages)}, status=400)

    if not text and not normalized_files:
        return JsonResponse({'error': 'message or image required'}, status=400)

    try:
        pm = _create_private_message(request.user, receiver, text, normalized_files)
        pm = PrivateMessage.objects.select_related('sender', 'receiver').prefetch_related('images').get(pk=pm.pk)
        payload = serialize_private_message(pm, viewer=request.user)
        payload['status'] = 'success'
        return JsonResponse(payload, status=201)
    except Exception:
        logger.exception('Failed to send private message via API')
        return JsonResponse({'error': 'failed to send message'}, status=500)


@require_http_methods(['PATCH', 'DELETE'])
def api_private_message_detail(request, pk):
    if not request.user.is_authenticated:
        return JsonResponse({'error': 'unauthorized'}, status=401)

    if is_rate_limited(request, 'pm'):
        return JsonResponse(
            {'error': 'Too many messages. Please try again later.'},
            status=429,
            headers={'Retry-After': str(settings.RATE_LIMITS['pm'][1])},
        )

    pm = _visible_private_message(request.user, pk)
    if pm is None:
        return JsonResponse({'error': 'message not found'}, status=404)

    other = _conversation_peer(request.user, pm)
    if other.banned or not other.is_active or is_blocked_between(request.user, other):
        return JsonResponse({'error': 'conversation unavailable'}, status=403)

    if request.method == 'DELETE':
        if pm.sender_id != request.user.pk:
            return JsonResponse({'error': 'you can only delete your own messages'}, status=403)
        if not pm.deleted:
            with transaction.atomic():
                locked = (
                    PrivateMessage.objects.select_for_update()
                    .filter(pk=pm.pk)
                    .first()
                )
                if locked is not None and not locked.deleted:
                    locked.deleted = True
                    locked.text = ''
                    locked.edited_at = None
                    locked.save(update_fields=['deleted', 'text', 'edited_at'])
                    locked.images.all().delete()
        return JsonResponse({'status': 'success', 'id': pk, 'deleted': True})

    if pm.sender_id != request.user.pk:
        return JsonResponse({'error': 'you can only edit your own messages'}, status=403)
    if pm.deleted:
        return JsonResponse({'error': 'cannot edit a deleted message'}, status=400)

    try:
        data = json.loads(request.body.decode('utf-8') or '{}')
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({'error': 'invalid JSON body'}, status=400)
    if not isinstance(data, dict):
        return JsonResponse({'error': 'JSON body must be an object'}, status=400)

    text = normalize_newlines(str(data.get('message') or '')).strip()
    if len(text) > PRIVATE_MESSAGE_MAX_LENGTH:
        return JsonResponse({'error': 'message is too long'}, status=400)
    if not text and not pm.images.exists():
        return JsonResponse({'error': 'message or image required'}, status=400)

    if text != pm.text:
        pm.text = text
        pm.edited_at = timezone.now()
        pm.save(update_fields=['text', 'edited_at'])
        pm = (
            PrivateMessage.objects.select_related('sender', 'receiver')
            .prefetch_related('images')
            .get(pk=pm.pk)
        )

    payload = serialize_private_message(pm, viewer=request.user)
    payload['status'] = 'success'
    return JsonResponse(payload)


def about(request):
    return render(request, 'about.html')


@login_required
@require_POST
@ratelimit('post')
def post_message(request):
    form = MessageForm(
        data=request.POST,
        files=request.FILES,
        user=request.user,
    )
    if not form.is_valid():
        _flash_form_errors(request, form)
        return redirect_back(request)

    try:
        _create_message_with_images(
            request.user,
            form.cleaned_data['text'],
            form.cleaned_data['hidden_from'],
            form.cleaned_data['images'],
        )
    except Exception:
        logger.exception('Failed to create message')
        messages.error(request, 'Could not save your post. Please try again.')
        return redirect_back(request)

    messages.success(request, 'Message posted successfully!')
    return redirect_back(request)


@login_required
@require_POST
@ratelimit('social')
def like_message(request, pk):
    is_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'
    msg = get_object_or_404(visible_messages_for(request.user), pk=pk)
    with transaction.atomic():
        if msg.liked_by.filter(pk=request.user.pk).exists():
            msg.liked_by.remove(request.user)
            liked = False
            clear_notifications(
                recipient=msg.author,
                actor=request.user,
                kind=Notification.KIND_LIKE,
                message=msg,
            )
            if not is_ajax:
                messages.info(request, 'Message unliked!')
        else:
            msg.liked_by.add(request.user)
            liked = True
            notify(
                recipient=msg.author,
                actor=request.user,
                kind=Notification.KIND_LIKE,
                message=msg,
            )
            if not is_ajax:
                messages.success(request, 'Message liked!')
    if is_ajax:
        return JsonResponse({'liked': liked, 'likes_count': visible_like_count(msg.liked_by, request.user)})
    return redirect_back(request)


@login_required
@require_POST
@ratelimit('social')
def favorite_message(request, pk):
    is_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'
    msg = get_object_or_404(visible_messages_for(request.user), pk=pk)
    msg.favorited_by.add(request.user)
    if not is_ajax:
        messages.success(request, 'Message added to favorites!')
    if is_ajax:
        return JsonResponse({'favorited': True})
    return redirect_back(request)


@login_required
def favorites(request):
    posts_qs = feed_messages_for(request.user).filter(favorited_by=request.user).order_by('-timestamp', '-id')
    page_obj = paginate_queryset(request, posts_qs, settings.POSTS_PER_PAGE)
    _prepare_posts(page_obj, request.user)
    return render(
        request,
        'favorites.html',
        {
            'posts': page_obj,
            'page_obj': page_obj,
            'reply_form': ReplyForm(),
            'community_users': list(active_community_users(request.user)),
        },
    )


@login_required
@require_POST
@ratelimit('social')
def unfavorite_message(request, pk):
    is_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'
    msg = get_object_or_404(visible_messages_for(request.user), pk=pk)
    msg.favorited_by.remove(request.user)
    if not is_ajax:
        messages.success(request, 'Message removed from favorites!')
    if is_ajax:
        return JsonResponse({'favorited': False})
    return redirect_back(request, fallback='favorites')


@login_required
@require_POST
@ratelimit('reply')
def reply(request, pk):
    msg = get_object_or_404(visible_messages_for(request.user), pk=pk)
    form = ReplyForm(request.POST, request.FILES)
    if not form.is_valid():
        _flash_form_errors(request, form)
        return redirect_back(request)
    parent = _resolve_reply_parent(msg, form.cleaned_data.get('parent_id'), request.user)
    if parent is False:
        messages.error(request, 'That reply is unavailable.')
        return redirect_back(request)
    saved_files = []
    try:
        with transaction.atomic():
            reply_obj = Reply.objects.create(
                message=msg,
                author=request.user,
                text=form.cleaned_data['text'],
                parent=parent,
            )
            _save_new_images(ReplyImage, 'reply', reply_obj, form.cleaned_data['images'], saved_files)
            sync_reply_tags_and_mentions(reply_obj)
            notify_reply_activity(reply_obj)
    except Exception:
        logger.exception('Failed to create reply')
        _cleanup_saved_files(saved_files)
        messages.error(request, 'Could not save your reply. Please try again.')
        return redirect_back(request)
    messages.success(request, 'Reply posted successfully!')
    return redirect_back(request)


@login_required
@require_POST
@ratelimit('post')
def delete_message(request, pk):
    if request.user.is_staff:
        msg = get_object_or_404(Message, pk=pk)
    else:
        msg = get_object_or_404(visible_messages_for(request.user), pk=pk)
        if msg.author_id != request.user.id:
            messages.error(request, 'You can only delete your own messages!')
            return redirect_back(request)
    with transaction.atomic():
        msg.delete()
        cleanup_unused_hashtags()
    messages.success(request, 'Message deleted successfully!')
    return redirect_back(request)


@login_required
@require_http_methods(VIEW_METHODS)
@ratelimit('post')
def edit_message(request, pk):
    msg = get_object_or_404(
        visible_messages_for(request.user).select_related('author').prefetch_related('images'),
        pk=pk,
    )
    if msg.author_id != request.user.id:
        messages.error(request, 'You can only edit your own messages!')
        return redirect_back(request)

    back_url = safe_back_url(request)
    initial = {
        'text': msg.text,
        'hidden_from': list(msg.hidden_from.values_list('pk', flat=True)),
    }
    if request.method == 'POST':
        valid_image_ids = {img.pk for img in msg.images.all()}
        remove_ids = set()
        for raw in request.POST.getlist('remove_images'):
            try:
                value = int(raw)
            except (TypeError, ValueError):
                continue
            if value in valid_image_ids:
                remove_ids.add(value)
        remaining_count = len(valid_image_ids - remove_ids)
        form = EditMessageForm(
            request.POST,
            request.FILES,
            user=request.user,
            initial=initial,
            existing_image_count=remaining_count,
            allow_empty_text=msg.is_quote,
        )
        if form.is_valid():
            saved_files = []
            try:
                with transaction.atomic():
                    previous_mention_ids = set(msg.mentions.values_list('pk', flat=True))
                    msg.text = form.cleaned_data['text']
                    msg.save(update_fields=['text'])
                    msg.hidden_from.set(form.cleaned_data['hidden_from'])
                    sync_message_tags_and_mentions(msg)
                    notify_post_mentions(msg, previous_ids=previous_mention_ids)
                    MessageImage.objects.filter(message=msg, pk__in=remove_ids).delete()
                    _save_new_images(
                        MessageImage,
                        'message',
                        msg,
                        form.cleaned_data['images'],
                        saved_files,
                    )
                    cleanup_unused_hashtags()
            except Exception:
                logger.exception('Failed to edit message %s', pk)
                _cleanup_saved_files(saved_files)
                messages.error(request, 'Could not save changes. Please try again.')
                query = urlencode({'next': back_url})
                return redirect(f'{request.path}?{query}')
            messages.success(request, 'Message edited successfully!')
            return redirect_back(request)
    else:
        form = EditMessageForm(
            user=request.user,
            initial=initial,
            existing_image_count=msg.images.count(),
            allow_empty_text=msg.is_quote,
        )

    return render(
        request,
        'edit_message.html',
        {
            'message': msg,
            'form': form,
            'back_url': back_url,
            'existing_images': msg.images.all(),
        },
    )


@login_required
@require_POST
@ratelimit('reply')
def delete_reply(request, pk):
    if request.user.is_staff:
        reply_obj = get_object_or_404(Reply.objects.select_related('author'), pk=pk)
    else:
        reply_obj = _visible_reply(request.user, pk)
        if reply_obj is None:
            raise Http404('Reply not found')
        if reply_obj.author_id != request.user.id:
            messages.error(request, 'You can only delete your own replies!')
            return redirect_back(request)
    reply_obj.delete()
    cleanup_unused_hashtags()
    messages.success(request, 'Reply deleted successfully!')
    return redirect_back(request)


@login_required
@require_http_methods(VIEW_METHODS)
@ratelimit('reply')
def edit_reply(request, pk):
    reply_obj = _visible_reply(request.user, pk)
    if reply_obj is None:
        raise Http404('Reply not found')
    reply_obj = (
        Reply.objects.select_related('author', 'message').prefetch_related('images').get(pk=reply_obj.pk)
    )
    if reply_obj.author_id != request.user.id:
        messages.error(request, 'You can only edit your own replies!')
        return redirect_back(request)
    back_url = safe_back_url(request)
    existing_images = list(reply_obj.images.all())
    if request.method == 'POST':
        valid_image_ids = {img.pk for img in existing_images}
        remove_ids = set()
        for raw in request.POST.getlist('remove_images'):
            try:
                value = int(raw)
            except (TypeError, ValueError):
                continue
            if value in valid_image_ids:
                remove_ids.add(value)
        remaining_count = len(valid_image_ids - remove_ids)
        form = EditReplyForm(
            request.POST,
            request.FILES,
            initial={'text': reply_obj.text},
            existing_image_count=remaining_count,
        )
        if form.is_valid():
            saved_files = []
            try:
                with transaction.atomic():
                    previous_mention_ids = set(reply_obj.mentions.values_list('pk', flat=True))
                    reply_obj.text = form.cleaned_data['text']
                    reply_obj.save(update_fields=['text'])
                    sync_reply_tags_and_mentions(reply_obj)
                    notify_reply_activity(
                        reply_obj,
                        previous_mention_ids=previous_mention_ids,
                        notify_author=False,
                    )
                    ReplyImage.objects.filter(reply=reply_obj, pk__in=remove_ids).delete()
                    _save_new_images(
                        ReplyImage,
                        'reply',
                        reply_obj,
                        form.cleaned_data['images'],
                        saved_files,
                    )
                    cleanup_unused_hashtags()
            except Exception:
                logger.exception('Failed to edit reply %s', pk)
                _cleanup_saved_files(saved_files)
                messages.error(request, 'Could not save changes. Please try again.')
                query = urlencode({'next': back_url})
                return redirect(f'{request.path}?{query}')
            messages.success(request, 'Reply edited successfully!')
            return redirect_back(request)
    else:
        form = EditReplyForm(
            initial={'text': reply_obj.text},
            existing_image_count=len(existing_images),
        )
    return render(
        request,
        'edit_reply.html',
        {
            'reply': reply_obj,
            'form': form,
            'back_url': back_url,
            'existing_images': existing_images,
        },
    )


@login_required
@require_http_methods(VIEW_METHODS)
@ratelimit('post')
def my_profile(request):
    user = request.user
    if request.method == 'POST':
        old_storage = user.profile_picture.storage if user.profile_picture else None
        old_name = user.profile_picture.name if user.profile_picture else ''
        form = ProfileForm(request.POST, request.FILES, instance=user)
        if form.is_valid():
            updated = None
            try:
                with transaction.atomic():
                    updated = form.save(commit=False)
                    updated.save()
                    new_name = updated.profile_picture.name if updated.profile_picture else ''
                    if old_name and old_name != new_name and old_storage is not None:
                        schedule_file_deletion(old_storage, old_name)
            except Exception:
                logger.exception('Failed to update profile for user %s', user.pk)
                if (
                    updated is not None
                    and updated.profile_picture
                    and updated.profile_picture.name
                    and updated.profile_picture.name != old_name
                    and getattr(updated.profile_picture, '_committed', False)
                ):
                    delete_stored_file(updated.profile_picture.storage, updated.profile_picture.name)
                messages.error(request, 'Could not update your profile. Please try again.')
            else:
                messages.success(request, 'Profile updated successfully!')
                return redirect('my_profile')
        profile_user = User.objects.get(pk=user.pk)
    else:
        form = ProfileForm(instance=user)
        profile_user = user

    tab = _profile_tab(request)
    posts_qs = _profile_posts_queryset(user, user, tab)
    pinned_post = _pinned_post_for(user, user, tab)
    if pinned_post is not None:
        posts_qs = posts_qs.exclude(pk=pinned_post.pk)
    page_obj = paginate_queryset(request, posts_qs, settings.POSTS_PER_PAGE)
    _prepare_posts(page_obj, user)
    if pinned_post is not None:
        _prepare_posts([pinned_post], user)
    blocked_rows = list(
        Block.objects.filter(blocker=user).select_related('blocked').order_by('created_at')
    )
    muted_rows = list(
        Mute.objects.filter(muter=user).select_related('muted').order_by('created_at')
    )
    return render(
        request,
        'my_profile.html',
        {
            'profile_user': profile_user,
            'posts': page_obj,
            'page_obj': page_obj,
            'form': form,
            'blocked_users': blocked_rows,
            'muted_users': muted_rows,
            'community_users': list(active_community_users(request.user)),
            'followers': list(visible_follow_users(profile_user.follower_users.all(), user)),
            'following_users': list(visible_follow_users(profile_user.following.all(), user)),
            'delete_account_form': DeleteAccountForm(user),
            'notification_form': NotificationPreferenceForm(instance=user),
            'profile_tab': tab,
            'pinned_post': pinned_post,
        },
    )


@login_required
def users_directory(request):
    q = (request.GET.get('q') or '').strip()[:200]
    user_list = (
        active_community_users(request.user)
        .annotate(
            follower_count=Count(
                'follower_users',
                filter=_visible_follow_count_filter(request.user, 'follower_users'),
                distinct=True,
            ),
            following_count=Count(
                'following',
                filter=_visible_follow_count_filter(request.user, 'following'),
                distinct=True,
            ),
        )
        .order_by('-follower_count', 'username')
    )
    if q:
        user_list = user_list.filter(Q(username__icontains=q) | Q(bio__icontains=q))
    page_obj = paginate_queryset(request, user_list, settings.USERS_PER_PAGE)
    following_ids = set(request.user.following.values_list('id', flat=True))
    return render(
        request,
        'users_directory.html',
        {
            'user_list': page_obj,
            'page_obj': page_obj,
            'following_ids': following_ids,
            'q': q,
        },
    )


@login_required
@require_POST
@ratelimit('social')
def follow_user(request, username):
    if request.user.username == username:
        messages.error(request, 'You cannot follow yourself!')
        return redirect_back(request, fallback='users_directory')
    target = community_user_or_none(username)
    if target is None:
        raise Http404('User not found')
    if is_blocked_between(request.user, target):
        messages.error(request, 'You cannot follow this user.')
        return redirect_back(request, fallback='users_directory')
    request.user.following.add(target)
    notify(
        recipient=target,
        actor=request.user,
        kind=Notification.KIND_FOLLOW,
    )
    messages.success(request, f'You are now following {username}!')
    return redirect_back(request, fallback='users_directory')


@login_required
@require_POST
@ratelimit('social')
def unfollow_user(request, username):
    target = community_user_or_none(username)
    if target is None:
        raise Http404('User not found')
    request.user.following.remove(target)
    clear_notifications(
        recipient=target,
        actor=request.user,
        kind=Notification.KIND_FOLLOW,
    )
    messages.success(request, f'You have unfollowed {username}.')
    return redirect_back(request, fallback='users_directory')


@login_required
@require_POST
@ratelimit('social')
def block_user(request, username):
    if request.user.username == username:
        messages.error(request, 'You cannot block yourself!')
        return redirect_back(request, fallback='users_directory')
    target = community_user_or_none(username)
    if target is None:
        raise Http404('User not found')
    with transaction.atomic():
        Block.objects.get_or_create(blocker=request.user, blocked=target)
        request.user.following.remove(target)
        target.following.remove(request.user)
    messages.success(request, f'You blocked {username}.')
    return redirect('users_directory')


@login_required
@require_POST
@ratelimit('social')
def unblock_user(request, username):
    target = community_user_or_none(username)
    if target is None:
        raise Http404('User not found')
    Block.objects.filter(blocker=request.user, blocked=target).delete()
    messages.success(request, f'You unblocked {username}.')
    return redirect_back(request, fallback='my_profile')


@login_required
def notifications_view(request):
    unread_ids = list(
        visible_notifications_for(request.user).filter(read=False).values_list('pk', flat=True)
    )
    if unread_ids:
        Notification.objects.filter(pk__in=unread_ids, recipient=request.user).update(read=True)
    page_obj = paginate_queryset(request, visible_notifications_for(request.user), settings.POSTS_PER_PAGE)
    return render(
        request,
        'notifications.html',
        {
            'notifications': page_obj,
            'page_obj': page_obj,
        },
    )


def _report_redirect(request, fallback='home'):
    return redirect_back(request, fallback=fallback)


@login_required
@require_POST
@ratelimit('report')
def report_post(request, pk):
    msg = get_object_or_404(visible_messages_for(request.user), pk=pk)
    if msg.author_id == request.user.id:
        messages.error(request, 'You cannot report your own post.')
        return _report_redirect(request)
    form = ReportForm(request.POST)
    if not form.is_valid():
        _flash_form_errors(request, form)
        return _report_redirect(request)
    Report.objects.create(
        reporter=request.user,
        target_type=Report.TARGET_POST,
        reported_user=msg.author,
        message=msg,
        reason=form.cleaned_data['reason'],
    )
    messages.success(request, 'Thanks. Your report was sent to the moderators.')
    return _report_redirect(request)


@login_required
@require_POST
@ratelimit('report')
def report_reply(request, pk):
    reply_obj = get_object_or_404(
        Reply.objects.select_related('author', 'message', 'message__author'),
        pk=pk,
        author__is_active=True,
        author__banned=False,
    )
    get_object_or_404(visible_messages_for(request.user), pk=reply_obj.message_id)
    if is_blocked_between(request.user, reply_obj.author):
        messages.error(request, 'You cannot report this reply.')
        return _report_redirect(request)
    if reply_obj.author_id == request.user.id:
        messages.error(request, 'You cannot report your own reply.')
        return _report_redirect(request)
    form = ReportForm(request.POST)
    if not form.is_valid():
        _flash_form_errors(request, form)
        return _report_redirect(request)
    Report.objects.create(
        reporter=request.user,
        target_type=Report.TARGET_REPLY,
        reported_user=reply_obj.author,
        message=reply_obj.message,
        reply=reply_obj,
        reason=form.cleaned_data['reason'],
    )
    messages.success(request, 'Thanks. Your report was sent to the moderators.')
    return _report_redirect(request)


@login_required
@require_POST
@ratelimit('report')
def report_user(request, username):
    target = get_object_or_404(User.objects.filter(is_active=True, banned=False), username=username)
    if target.pk == request.user.pk:
        messages.error(request, 'You cannot report yourself.')
        return redirect('profile', username=username)
    if is_blocked_between(request.user, target):
        messages.error(request, 'You cannot report this user.')
        return redirect('profile', username=username)
    form = ReportForm(request.POST)
    if not form.is_valid():
        _flash_form_errors(request, form)
        return redirect('profile', username=username)
    Report.objects.create(
        reporter=request.user,
        target_type=Report.TARGET_USER,
        reported_user=target,
        reason=form.cleaned_data['reason'],
    )
    messages.success(request, 'Thanks. Your report was sent to the moderators.')
    return redirect('profile', username=username)


@login_required
@require_http_methods(VIEW_METHODS)
@ratelimit('login')
def delete_account(request):
    form = DeleteAccountForm(request.user, request.POST if request.method == 'POST' else None)
    if request.method == 'POST' and form.is_valid():
        user = request.user
        logout(request)
        user.delete()
        messages.success(request, 'Your account has been deleted.')
        return redirect('login')
    return render(request, 'delete_account.html', {'form': form})


def page_not_found(request, exception):
    return render(request, '404.html', status=404)


@login_required
@require_http_methods(['GET', 'HEAD'])
def serve_protected_media(request, path):
    relative_name = (path or '').lstrip('/')
    if not relative_name:
        raise Http404('File not found')
    try:
        full_path = safe_join(str(settings.MEDIA_ROOT), relative_name)
    except ValueError:
        raise Http404('File not found')
    allowed, cache_control = media_access_for(request.user, relative_name)
    if not allowed:
        raise Http404('File not found')
    try:
        handle = open(full_path, 'rb')
    except OSError:
        raise Http404('File not found')
    content_type, encoding = mimetypes.guess_type(full_path)
    response = FileResponse(handle, content_type=content_type or 'application/octet-stream')
    if encoding:
        response['Content-Encoding'] = encoding
    response['Cache-Control'] = cache_control or 'private, no-store'
    response['X-Content-Type-Options'] = 'nosniff'
    return response


@require_http_methods(['GET', 'HEAD'])
def web_manifest(request):
    manifest = {
        'name': 'Message Board',
        'short_name': 'Message Board',
        'description': 'Community conversations, stories, and private chats.',
        'start_url': '/',
        'scope': '/',
        'display': 'standalone',
        'background_color': '#070707',
        'theme_color': '#070707',
        'icons': [
            {
                'src': staticfiles_storage.url('icon.png'),
                'sizes': '512x512',
                'type': 'image/png',
                'purpose': 'any',
            },
            {
                'src': staticfiles_storage.url('icons/icon-192.png'),
                'sizes': '192x192',
                'type': 'image/png',
                'purpose': 'any',
            },
            {
                'src': staticfiles_storage.url('icons/icon-maskable-192.png'),
                'sizes': '192x192',
                'type': 'image/png',
                'purpose': 'maskable',
            },
            {
                'src': staticfiles_storage.url('icons/icon-maskable-512.png'),
                'sizes': '512x512',
                'type': 'image/png',
                'purpose': 'maskable',
            },
        ],
    }
    response = HttpResponse(
        json.dumps(manifest, indent=2),
        content_type='application/manifest+json',
    )
    response['Cache-Control'] = 'public, max-age=3600'
    return response


@require_http_methods(['GET', 'HEAD'])
def favicon_redirect(request):
    return redirect(staticfiles_storage.url('favicon.ico'))


def _conversation_peer_or_redirect(request, username):
    if username == request.user.username:
        messages.error(request, 'You cannot use this action on yourself.')
        return None, redirect('private_messages')
    other = community_user_or_none(username)
    if other is None:
        raise Http404('User not found')
    if is_blocked_between(request.user, other):
        messages.error(request, 'This conversation is unavailable.')
        return None, redirect('private_messages')
    return other, None


@login_required
@require_http_methods(VIEW_METHODS)
@ratelimit('post')
def quote_message(request, pk):
    source = get_object_or_404(visible_messages_for(request.user), pk=pk)
    target = quote_target_for(source)
    if target is None or not visible_messages_for(request.user).filter(pk=target.pk).exists():
        messages.error(request, 'That post is unavailable.')
        return redirect_back(request)
    back_url = safe_back_url(request)
    if request.method == 'POST':
        form = QuoteForm(request.POST, request.FILES, user=request.user)
        if form.is_valid():
            try:
                _create_message_with_images(
                    request.user,
                    form.cleaned_data['text'],
                    form.cleaned_data['hidden_from'],
                    form.cleaned_data['images'],
                    quoted_message=target,
                )
            except Exception:
                logger.exception('Failed to quote message %s', pk)
                messages.error(request, 'Could not save your quote. Please try again.')
                return redirect_back(request)
            messages.success(request, 'Quote posted successfully!')
            return redirect_back(request)
        _flash_form_errors(request, form)
    else:
        form = QuoteForm(user=request.user)
    _prepare_posts([source], request.user)
    return render(
        request,
        'quote_message.html',
        {
            'source': source,
            'target': target,
            'form': form,
            'back_url': back_url,
            'community_users': list(active_community_users(request.user)),
        },
    )


@login_required
@require_POST
@ratelimit('social')
def pin_message(request, pk):
    msg = get_object_or_404(visible_messages_for(request.user), pk=pk)
    if msg.author_id != request.user.id:
        messages.error(request, 'You can only pin your own posts.')
        return redirect_back(request)
    request.user.pinned_message = msg
    request.user.save(update_fields=['pinned_message'])
    messages.success(request, 'Post pinned to your profile.')
    return redirect_back(request)


@login_required
@require_POST
@ratelimit('social')
def unpin_message(request, pk):
    msg = get_object_or_404(visible_messages_for(request.user), pk=pk)
    if request.user.pinned_message_id == msg.pk:
        request.user.pinned_message = None
        request.user.save(update_fields=['pinned_message'])
        messages.success(request, 'Post unpinned.')
    return redirect_back(request)


@login_required
def message_likes(request, pk):
    msg = get_object_or_404(visible_messages_for(request.user), pk=pk)
    likers = visible_follow_users(msg.liked_by.all(), request.user)
    page_obj = paginate_queryset(request, likers, settings.USERS_PER_PAGE)
    return render(
        request,
        'message_likes.html',
        {
            'msg': msg,
            'likers': page_obj,
            'page_obj': page_obj,
            'back_url': safe_back_url(request, fallback='home'),
        },
    )


@login_required
@require_POST
@ratelimit('social')
def like_reply(request, pk):
    is_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'
    reply_obj = _visible_reply(request.user, pk)
    if reply_obj is None:
        if is_ajax:
            return JsonResponse({'error': 'not found'}, status=404)
        raise Http404('Reply not found')
    with transaction.atomic():
        if reply_obj.liked_by.filter(pk=request.user.pk).exists():
            reply_obj.liked_by.remove(request.user)
            liked = False
            clear_notifications(
                recipient=reply_obj.author,
                actor=request.user,
                kind=Notification.KIND_REPLY_LIKE,
                message=reply_obj.message,
            )
        else:
            reply_obj.liked_by.add(request.user)
            liked = True
            notify(
                recipient=reply_obj.author,
                actor=request.user,
                kind=Notification.KIND_REPLY_LIKE,
                message=reply_obj.message,
                reply=reply_obj,
            )
    if is_ajax:
        return JsonResponse({'liked': liked, 'likes_count': visible_like_count(reply_obj.liked_by, request.user)})
    return redirect_back(request)


@login_required
@require_http_methods(VIEW_METHODS)
@ratelimit('pm')
def share_message(request, pk):
    msg = get_object_or_404(visible_messages_for(request.user), pk=pk)
    back_url = safe_back_url(request)
    if request.method == 'POST':
        form = SharePostForm(request.POST, user=request.user, post=msg)
        if form.is_valid():
            try:
                _create_private_message(
                    request.user,
                    form.cleaned_data['receiver'],
                    form.cleaned_data['text'],
                    [],
                    shared_message=msg,
                )
            except Exception:
                logger.exception('Failed to share message %s', pk)
                messages.error(request, 'Could not share that post. Please try again.')
                return redirect_back(request)
            messages.success(request, 'Post shared.')
            return redirect('conversation', username=form.cleaned_data['receiver'].username)
        _flash_form_errors(request, form)
    else:
        form = SharePostForm(user=request.user, post=msg)
    return render(
        request,
        'share_message.html',
        {
            'msg': msg,
            'form': form,
            'back_url': back_url,
            'community_users': list(active_community_users(request.user)),
        },
    )


@login_required
@require_POST
@ratelimit('social')
def mute_user(request, username):
    if request.user.username == username:
        messages.error(request, 'You cannot mute yourself.')
        return redirect_back(request, fallback='users_directory')
    target = get_object_or_404(User.objects.filter(is_active=True, banned=False), username=username)
    if is_blocked_between(request.user, target):
        messages.error(request, 'You cannot mute this user.')
        return redirect_back(request, fallback='users_directory')
    Mute.objects.get_or_create(muter=request.user, muted=target)
    messages.success(request, f'You muted {username}.')
    return redirect_back(request, fallback='users_directory')


@login_required
@require_POST
@ratelimit('social')
def unmute_user(request, username):
    target = community_user_or_none(username)
    if target is None:
        raise Http404('User not found')
    Mute.objects.filter(muter=request.user, muted=target).delete()
    messages.success(request, f'You unmuted {username}.')
    return redirect_back(request, fallback='my_profile')


@login_required
@require_POST
def save_notification_preferences(request):
    form = NotificationPreferenceForm(request.POST, instance=request.user)
    if form.is_valid():
        form.save()
        messages.success(request, 'Notification preferences saved.')
    else:
        _flash_form_errors(request, form)
    return redirect('my_profile')


@login_required
@require_POST
@ratelimit('social')
def pin_conversation(request, username):
    other, error = _conversation_peer_or_redirect(request, username)
    if error:
        return error
    ConversationPin.objects.get_or_create(user=request.user, other=other)
    messages.success(request, f'Pinned chat with {username}.')
    return redirect('conversation', username=username)


@login_required
@require_POST
@ratelimit('social')
def unpin_conversation(request, username):
    other, error = _conversation_peer_or_redirect(request, username)
    if error:
        return error
    ConversationPin.objects.filter(user=request.user, other=other).delete()
    messages.success(request, f'Unpinned chat with {username}.')
    return redirect('conversation', username=username)


@login_required
@require_POST
@ratelimit('social')
def mute_conversation(request, username):
    other, error = _conversation_peer_or_redirect(request, username)
    if error:
        return error
    ConversationMute.objects.get_or_create(user=request.user, other=other)
    messages.success(request, f'Muted chat with {username}.')
    return redirect('conversation', username=username)


@login_required
@require_POST
@ratelimit('social')
def unmute_conversation(request, username):
    other, error = _conversation_peer_or_redirect(request, username)
    if error:
        return error
    ConversationMute.objects.filter(user=request.user, other=other).delete()
    messages.success(request, f'Unmuted chat with {username}.')
    return redirect('conversation', username=username)
