from .common import *  # noqa: F403
from .common import (
    _flash_form_errors,
    _prepare_posts,
    _visible_message_or_404,
)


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

@login_required
def profile(request, username):
    profile_user = get_object_or_404(
        User.objects.filter(is_active=True, banned=False),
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
    clear_request_cache()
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
    clear_request_cache()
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
    msg = _visible_message_or_404(request.user, pk)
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
    if not message_is_visible(request.user, reply_obj.message_id):
        raise Http404('Reply not found')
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
    clear_request_cache()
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
    clear_request_cache()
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

