import json

from django.contrib import messages
from django.contrib.auth import login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_http_methods, require_POST

from .forms import (
    EditMessageForm,
    EditReplyForm,
    LoginForm,
    MessageForm,
    PrivateMessageForm,
    ProfileForm,
    ReplyForm,
    SignUpForm,
    UserPasswordChangeForm,
    validate_uploaded_images,
)
from .helpers import (
    conversations_for,
    mark_thread_read,
    message_queryset,
    normalize_newlines,
    redirect_back,
    safe_back_url,
    serialize_private_message,
    thread_queryset,
)
from .models import Message, MessageImage, PrivateMessage, PrivateMessageImage, Reply, User


def _permanent_login(request, user):
    login(request, user)
    request.session.set_expiry(60 * 60 * 24 * 7)


def _visible_messages():
    return message_queryset()


def _save_message_images(message, files):
    for uploaded in files:
        if uploaded and uploaded.name:
            MessageImage.objects.create(message=message, image=uploaded)


def _save_private_message_images(private_message, files):
    for uploaded in files:
        if uploaded and uploaded.name:
            PrivateMessageImage.objects.create(private_message=private_message, image=uploaded)


def _community_users(exclude_user=None):
    queryset = User.objects.all()
    if exclude_user is not None:
        queryset = queryset.exclude(pk=exclude_user.pk)
    return queryset


@login_required
def home(request):
    feed = (
        _visible_messages()
        .exclude(hidden_from=request.user)
        .order_by('-timestamp', '-id')
    )
    return render(
        request,
        'index.html',
        {
            'messages_list': feed,
            'community_users': User.objects.all(),
            'message_form': MessageForm(user=request.user),
            'reply_form': ReplyForm(),
        },
    )


@require_http_methods(['GET', 'HEAD', 'POST'])
def signup(request):
    if request.user.is_authenticated:
        return redirect('home')
    form = SignUpForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        user = form.save()
        _permanent_login(request, user)
        messages.success(request, 'Sign-up successful! You are now logged in.')
        return redirect('home')
    return render(request, 'signup.html', {'form': form})


@require_http_methods(['GET', 'HEAD', 'POST'])
def login_view(request):
    if request.user.is_authenticated:
        messages.error(request, 'You are already logged in!')
        return redirect('home')

    form = LoginForm(request, data=request.POST or None)
    if request.method == 'POST':
        username = (request.POST.get('username') or '').strip()
        banned_user = User.objects.filter(username=username, banned=True).first()
        if banned_user:
            form.add_error(None, 'Your account has been banned. Please contact an administrator.')
            return render(request, 'login.html', {'form': form})
        if form.is_valid():
            _permanent_login(request, form.get_user())
            messages.success(request, 'Login successful!')
            return redirect('home')
    return render(request, 'login.html', {'form': form})


@require_POST
def logout_view(request):
    logout(request)
    messages.success(request, 'You have been logged out.')
    return redirect('login')


def profile(request, username):
    profile_user = get_object_or_404(
        User.objects.prefetch_related('follower_users', 'following'),
        username=username,
    )
    posts = _visible_messages().filter(author=profile_user).order_by('-timestamp', '-id')
    if request.user.is_authenticated:
        posts = posts.exclude(hidden_from=request.user)
    notifications = []
    if request.user.is_authenticated and request.user.pk == profile_user.pk:
        mentioned = _visible_messages().filter(text__icontains=f'@{username}')
        notifications = [
            f'You were mentioned by {msg.author.username} in a message!'
            for msg in mentioned
        ]
    is_following = (
        request.user.is_authenticated
        and request.user.following.filter(pk=profile_user.pk).exists()
    )
    return render(
        request,
        'profile.html',
        {
            'profile_user': profile_user,
            'posts': posts,
            'notifications': notifications,
            'is_following': is_following,
        },
    )


def view_hashtag(request, tag):
    search_tag = f'#{tag}'
    posts = _visible_messages().filter(text__icontains=search_tag).order_by('-timestamp', '-id')
    if request.user.is_authenticated:
        posts = posts.exclude(hidden_from=request.user)
    return render(
        request,
        'hashtag.html',
        {
            'tag': tag,
            'posts': posts,
        },
    )


@login_required
@require_http_methods(['GET', 'HEAD', 'POST'])
def change_password(request):
    form = UserPasswordChangeForm(request.user, request.POST or None)
    if request.method == 'POST' and form.is_valid():
        user = form.save()
        update_session_auth_hash(request, user)
        messages.success(request, 'Password changed successfully!')
        return redirect('home')
    if request.method == 'POST' and form.errors:
        messages.error(request, 'Could not change password. Check the form and try again.')
    return render(request, 'change_password.html', {'form': form})


def _inbox_context(request, other=None, thread=None):
    return {
        'conversations': conversations_for(request.user),
        'community_users': _community_users(exclude_user=request.user),
        'active_user': other,
        'thread': thread or [],
        'form': PrivateMessageForm(user=request.user),
    }


def _send_private_message(request, receiver, text, files):
    pm = PrivateMessage.objects.create(
        sender=request.user,
        receiver=receiver,
        text=text,
        read=False,
    )
    _save_private_message_images(pm, files)
    return pm


@login_required
@ensure_csrf_cookie
@require_http_methods(['GET', 'HEAD', 'POST'])
def private_messages_view(request):
    if request.method == 'POST':
        return _handle_private_message_post(request)
    return render(request, 'private_messages.html', _inbox_context(request))


@login_required
@ensure_csrf_cookie
@require_http_methods(['GET', 'HEAD', 'POST'])
def conversation_view(request, username):
    other = get_object_or_404(User, username=username)
    if other.pk == request.user.pk:
        messages.error(request, 'You cannot send a message to yourself!')
        return redirect('private_messages')
    if request.method == 'POST':
        return _handle_private_message_post(request, other=other)
    mark_thread_read(request.user, other)
    thread = list(thread_queryset(request.user, other))
    return render(
        request,
        'private_messages.html',
        _inbox_context(request, other=other, thread=thread),
    )


def _handle_private_message_post(request, other=None):
    form = PrivateMessageForm(request.POST, user=request.user)
    files = request.FILES.getlist('pm_images')
    fallback = 'private_messages'
    if other is not None:
        fallback = 'conversation'
    if files and not validate_uploaded_images(files):
        messages.error(request, 'Invalid file type for private message image.')
        if other is not None:
            return redirect('conversation', username=other.username)
        return redirect('private_messages')
    if form.is_valid():
        receiver = form.cleaned_data['receiver']
        text = form.cleaned_data['text']
        if not text and not files:
            messages.error(request, 'Message cannot be empty!')
            return redirect('conversation', username=receiver.username)
        try:
            _send_private_message(request, receiver, text, files)
        except OSError:
            messages.error(request, 'Error uploading private message image!')
            return redirect('conversation', username=receiver.username)
        return redirect('conversation', username=receiver.username)
    for error in form.errors.values():
        messages.error(request, error[0])
    if other is not None:
        return redirect('conversation', username=other.username)
    return redirect(fallback)


@ensure_csrf_cookie
@require_http_methods(['GET', 'HEAD', 'POST'])
def api_private_messages(request):
    if not request.user.is_authenticated:
        return JsonResponse({'error': 'unauthorized'}, status=401)

    if request.method == 'GET':
        other_name = (request.GET.get('with') or '').strip()
        if not other_name:
            return JsonResponse({'error': 'with is required'}, status=400)
        other = User.objects.filter(username=other_name).first()
        if other is None:
            return JsonResponse({'error': 'user not found'}, status=404)
        qs = thread_queryset(request.user, other)
        since_id = request.GET.get('since_id')
        if since_id is not None:
            try:
                qs = qs.filter(id__gt=int(since_id))
            except (TypeError, ValueError):
                pass
        mark_thread_read(request.user, other)
        items = [serialize_private_message(pm) for pm in qs]
        return JsonResponse(items, safe=False)

    files = []
    hide_from = []
    if request.content_type and request.content_type.startswith('multipart/form-data'):
        receiver_name = (request.POST.get('receiver') or '').strip()
        text = normalize_newlines(request.POST.get('message') or request.POST.get('text') or '').strip()
        files = request.FILES.getlist('pm_images') or request.FILES.getlist('images')
        hide_from = request.POST.getlist('hide_from')
    else:
        try:
            data = json.loads(request.body.decode('utf-8') or '{}')
        except (json.JSONDecodeError, UnicodeDecodeError):
            data = {}
        receiver_name = (data.get('receiver') or '').strip()
        text = normalize_newlines(data.get('message') or '').strip()
        hide_from = data.get('hide_from', []) or []

    if files and not validate_uploaded_images(files):
        return JsonResponse({'error': 'invalid file type'}, status=400)
    if not receiver_name or (not text and not files):
        return JsonResponse({'error': 'receiver and message required'}, status=400)
    if receiver_name == request.user.username:
        return JsonResponse({'error': 'cannot send message to yourself'}, status=400)
    receiver = User.objects.filter(username=receiver_name).first()
    if not receiver:
        return JsonResponse({'error': 'user not found'}, status=404)

    try:
        pm = _send_private_message(request, receiver, text, files)
        hidden_users = User.objects.filter(username__in=hide_from)
        if hidden_users:
            pm.hidden_from.set(hidden_users)
        pm = thread_queryset(request.user, receiver).get(pk=pm.pk)
        payload = serialize_private_message(pm)
        payload['status'] = 'success'
        return JsonResponse(payload, status=201)
    except Exception:
        return JsonResponse({'error': 'failed to send message'}, status=500)


def about(request):
    return render(request, 'about.html')


@login_required
@require_POST
def post_message(request):
    form = MessageForm(request.POST, user=request.user)
    files = request.FILES.getlist('images')
    if files and not validate_uploaded_images(files):
        messages.error(request, 'Invalid file type. Only PNG, JPG, JPEG, and GIF files are allowed.')
        return redirect_back(request)
    if not form.is_valid():
        for error in form.errors.values():
            messages.error(request, error[0])
        return redirect_back(request)

    msg = Message.objects.create(
        author=request.user,
        text=form.cleaned_data['text'],
    )
    hidden_users = form.cleaned_data.get('hidden_from')
    if hidden_users:
        msg.hidden_from.set(hidden_users)
    try:
        _save_message_images(msg, files)
    except OSError:
        messages.error(request, 'Error uploading image!')
        return redirect_back(request)
    messages.success(request, 'Message posted successfully!')
    return redirect_back(request)


@login_required
@require_POST
def like_message(request, pk):
    msg = get_object_or_404(Message, pk=pk)
    if msg.hidden_from.filter(pk=request.user.pk).exists():
        messages.error(request, 'You cannot like a message hidden from you!')
        return redirect_back(request)
    if msg.liked_by.filter(pk=request.user.pk).exists():
        msg.liked_by.remove(request.user)
        messages.info(request, 'Message unliked!')
    else:
        msg.liked_by.add(request.user)
        messages.success(request, 'Message liked!')
    return redirect_back(request)


@login_required
@require_POST
def favorite_message(request, pk):
    msg = get_object_or_404(Message, pk=pk)
    if request.user.favorite_messages.filter(pk=msg.pk).exists():
        messages.info(request, 'Message is already in favorites!')
    else:
        request.user.favorite_messages.add(msg)
        messages.success(request, 'Message added to favorites!')
    return redirect_back(request)


@login_required
def favorites(request):
    posts = (
        _visible_messages()
        .filter(favorited_by=request.user)
        .order_by('-timestamp', '-id')
    )
    return render(
        request,
        'favorites.html',
        {
            'posts': posts,
            'reply_form': ReplyForm(),
        },
    )


@login_required
@require_POST
def unfavorite_message(request, pk):
    msg = get_object_or_404(Message, pk=pk)
    if request.user.favorite_messages.filter(pk=msg.pk).exists():
        request.user.favorite_messages.remove(msg)
        messages.success(request, 'Message removed from favorites!')
    else:
        messages.info(request, 'Message was not in favorites!')
    return redirect_back(request, fallback='favorites')


@login_required
@require_POST
def reply(request, pk):
    msg = get_object_or_404(Message, pk=pk)
    form = ReplyForm(request.POST)
    if not form.is_valid():
        for error in form.errors.values():
            messages.error(request, error[0])
        return redirect_back(request)
    Reply.objects.create(message=msg, author=request.user, text=form.cleaned_data['text'])
    messages.success(request, 'Reply posted successfully!')
    return redirect_back(request)


@login_required
@require_POST
def delete_message(request, pk):
    msg = get_object_or_404(Message, pk=pk)
    if msg.author_id != request.user.id and not request.user.is_staff:
        messages.error(request, 'You can only delete your own messages!')
        return redirect_back(request)
    msg.delete()
    messages.success(request, 'Message deleted successfully!')
    return redirect_back(request)


@login_required
@require_http_methods(['GET', 'HEAD', 'POST'])
def edit_message(request, pk):
    msg = get_object_or_404(message_queryset(), pk=pk)
    if msg.author_id != request.user.id:
        messages.error(request, 'You can only edit your own messages!')
        return redirect_back(request)
    back_url = safe_back_url(request)
    form = EditMessageForm(request.POST or None, initial={'text': msg.text})
    if request.method == 'POST':
        if form.is_valid():
            msg.text = form.cleaned_data['text']
            msg.save(update_fields=['text'])
            messages.success(request, 'Message edited successfully!')
            return redirect_back(request)
        messages.error(request, 'Message cannot be empty!')
        return redirect_back(request)
    return render(
        request,
        'edit_message.html',
        {'message': msg, 'form': form, 'back_url': back_url},
    )


@login_required
@require_POST
def delete_reply(request, pk):
    reply_obj = get_object_or_404(Reply.objects.select_related('author'), pk=pk)
    if reply_obj.author_id != request.user.id and not request.user.is_staff:
        messages.error(request, 'You can only delete your own replies!')
        return redirect_back(request)
    reply_obj.delete()
    messages.success(request, 'Reply deleted successfully!')
    return redirect_back(request)


@login_required
@require_http_methods(['GET', 'HEAD', 'POST'])
def edit_reply(request, pk):
    reply_obj = get_object_or_404(Reply.objects.select_related('author', 'message'), pk=pk)
    if reply_obj.author_id != request.user.id:
        messages.error(request, 'You can only edit your own replies!')
        return redirect_back(request)
    back_url = safe_back_url(request)
    form = EditReplyForm(request.POST or None, initial={'text': reply_obj.text})
    if request.method == 'POST':
        if form.is_valid():
            reply_obj.text = form.cleaned_data['text']
            reply_obj.save(update_fields=['text'])
            messages.success(request, 'Reply edited successfully!')
            return redirect_back(request)
        messages.error(request, 'Reply cannot be empty!')
        return redirect_back(request)
    return render(
        request,
        'edit_reply.html',
        {
            'reply': reply_obj,
            'form': form,
            'back_url': back_url,
        },
    )


@login_required
@require_http_methods(['GET', 'HEAD', 'POST'])
def my_profile(request):
    user = request.user
    form = ProfileForm(request.POST or None, request.FILES or None, instance=user)
    if request.method == 'POST':
        old_picture = user.profile_picture.name if user.profile_picture else ''
        if form.is_valid():
            updated = form.save(commit=False)
            new_picture = form.cleaned_data.get('profile_picture')
            if old_picture and new_picture and getattr(new_picture, 'name', None) and old_picture != updated.profile_picture.name:
                user.profile_picture.delete(save=False)
            updated.save()
            messages.success(request, 'Profile updated successfully!')
            return redirect('my_profile')
        for error in form.errors.values():
            messages.error(request, error[0])
        return redirect('my_profile')

    posts = _visible_messages().filter(author=user).order_by('-timestamp', '-id')
    return render(
        request,
        'my_profile.html',
        {
            'profile_user': user,
            'posts': posts,
            'form': form,
        },
    )


@login_required
def users_directory(request):
    user_list = (
        User.objects.exclude(pk=request.user.pk)
        .annotate(follower_count=Count('follower_users'))
        .prefetch_related('follower_users', 'following')
        .order_by('-follower_count', 'username')
    )
    following_ids = set(request.user.following.values_list('id', flat=True))
    return render(
        request,
        'users_directory.html',
        {
            'user_list': user_list,
            'following_ids': following_ids,
        },
    )


@login_required
@require_POST
def follow_user(request, username):
    if request.user.username == username:
        messages.error(request, 'You cannot follow yourself!')
        return redirect_back(request, fallback='users_directory')
    target = get_object_or_404(User, username=username)
    request.user.following.add(target)
    messages.success(request, f'You are now following {username}!')
    return redirect_back(request, fallback='users_directory')


@login_required
@require_POST
def unfollow_user(request, username):
    target = get_object_or_404(User, username=username)
    request.user.following.remove(target)
    messages.success(request, f'You have unfollowed {username}.')
    return redirect_back(request, fallback='users_directory')


def page_not_found(request, exception):
    return render(request, '404.html', status=404)
