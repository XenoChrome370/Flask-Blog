from .common import *  # noqa: F403
from .common import (
    _cleanup_saved_files,
    _flash_form_errors,
    _prepare_posts,
    _resolve_reply_parent,
    _save_new_images,
    _visible_message_or_404,
    _visible_reply,
)
from .inbox import _create_private_message
from .social import _visible_follow_count_filter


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
        },
    )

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
    try:
        msg = _visible_message_or_404(request.user, pk)
    except Http404:
        if is_ajax:
            return JsonResponse({'error': 'not found'}, status=404)
        raise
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
    msg = _visible_message_or_404(request.user, pk)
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
        },
    )

@login_required
@require_POST
@ratelimit('social')
def unfavorite_message(request, pk):
    is_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'
    msg = _visible_message_or_404(request.user, pk)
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
    msg = _visible_message_or_404(request.user, pk)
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
        msg = _visible_message_or_404(request.user, pk)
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
            'hidden_from_users': list(msg.hidden_from.all()),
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
def quote_message(request, pk):
    source = get_object_or_404(visible_messages_for(request.user), pk=pk)
    target = quote_target_for(source)
    if target is None or not message_is_visible(request.user, target.pk):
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
        },
    )

@login_required
@require_POST
@ratelimit('social')
def pin_message(request, pk):
    msg = _visible_message_or_404(request.user, pk)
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
    msg = _visible_message_or_404(request.user, pk)
    if request.user.pinned_message_id == msg.pk:
        request.user.pinned_message = None
        request.user.save(update_fields=['pinned_message'])
        messages.success(request, 'Post unpinned.')
    return redirect_back(request)

@login_required
def message_likes(request, pk):
    msg = _visible_message_or_404(request.user, pk)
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
    msg = _visible_message_or_404(request.user, pk)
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
        },
    )

