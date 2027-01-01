from .common import *  # noqa: F403
from .common import (
    _cleanup_saved_files,
    _flash_form_errors,
    _save_new_images,
)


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

def _inbox_context(request, other=None, thread=None, has_older=False, next_before_id=None):
    q = (request.GET.get('q') or '').strip()[:PM_SEARCH_MAX_LENGTH]
    search_results = search_private_messages(request.user, q) if q else []
    thread_items = list(thread) if thread is not None else []
    visible_ids = visible_shared_post_ids(thread_items, request.user)
    for pm in thread_items:
        pm.shared_post = None
        if not pm.deleted and pm.shared_message_id:
            pm.shared_post = serialize_shared_post(pm, viewer=request.user, visible_ids=visible_ids)
    return {
        'conversations': conversations_for(request.user),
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

        visible_ids = visible_shared_post_ids(items, request.user)
        payload = {
            'results': [
                serialize_private_message(pm, viewer=request.user, visible_ids=visible_ids)
                for pm in items
            ],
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
        raw_message = data.get('message')
        if raw_message is None:
            raw_message = ''
        if not isinstance(raw_message, str):
            return JsonResponse({'error': 'message must be a string'}, status=400)
        text = normalize_newlines(raw_message).strip()

    if not receiver_name:
        return JsonResponse({'error': 'receiver is required'}, status=400)
    if len(text) > PRIVATE_MESSAGE_MAX_LENGTH:
        return JsonResponse({'error': 'message is too long'}, status=400)

    receiver, error, status = resolve_message_receiver(request.user, receiver_name)
    if error:
        return JsonResponse({'error': error}, status=status)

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

    raw_message = data.get('message')
    if raw_message is None:
        raw_message = ''
    if not isinstance(raw_message, str):
        return JsonResponse({'error': 'message must be a string'}, status=400)
    text = normalize_newlines(raw_message).strip()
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

@require_http_methods(['GET', 'HEAD'])
def api_users(request):
    if not request.user.is_authenticated:
        return JsonResponse({'error': 'unauthorized'}, status=401)
    query = (request.GET.get('q') or '').strip()[:150]
    try:
        limit = int(request.GET.get('limit') or 8)
    except (TypeError, ValueError):
        return JsonResponse({'error': 'invalid limit'}, status=400)
    limit = max(1, min(limit, 20))
    users = active_community_users(request.user).order_by('username')
    if query:
        users = users.filter(username__icontains=query)
    results = [
        {
            'id': user.pk,
            'username': user.username,
            'profile_picture': user.profile_picture.url if user.profile_picture else '',
        }
        for user in users[:limit]
    ]
    return JsonResponse({'results': results})

@require_http_methods(['GET', 'HEAD'])
def api_conversations(request):
    if not request.user.is_authenticated:
        return JsonResponse({'error': 'unauthorized'}, status=401)
    conversations = conversations_for(request.user)
    return JsonResponse({
        'unread_count': unread_count_for(request.user),
        'conversations': [serialize_conversation(conv, request.user) for conv in conversations],
    })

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
@require_POST
@ratelimit('social')
def pin_conversation(request, username):
    other, error = _conversation_peer_or_redirect(request, username)
    if error:
        return error
    ConversationPin.objects.get_or_create(user=request.user, other=other)
    clear_request_cache()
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
    clear_request_cache()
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
    clear_request_cache()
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
    clear_request_cache()
    messages.success(request, f'Unmuted chat with {username}.')
    return redirect('conversation', username=username)

