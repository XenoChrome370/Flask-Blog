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
    message_queryset,
    normalize_newlines,
    private_message_queryset,
    serialize_private_message,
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
            messages.error(request, 'Your account has been banned. Please contact an administrator.')
            return render(request, 'login.html', {'form': form})
        if form.is_valid():
            _permanent_login(request, form.get_user())
            messages.success(request, 'Login successful!')
            return redirect('home')
        messages.error(request, 'Invalid username or password!')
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


@login_required
@ensure_csrf_cookie
@require_http_methods(['GET', 'HEAD', 'POST'])
def private_messages_view(request):
    form = PrivateMessageForm(request.POST or None, user=request.user)
    if request.method == 'POST':
        files = request.FILES.getlist('pm_images')
        if files and not validate_uploaded_images(files):
            messages.error(request, 'Invalid file type for private message image.')
            return redirect('private_messages')
        if form.is_valid():
            pm = PrivateMessage.objects.create(
                sender=request.user,
                receiver=form.cleaned_data['receiver'],
                text=form.cleaned_data['text'],
                read=False,
            )
            try:
                _save_private_message_images(pm, files)
            except OSError:
                messages.error(request, 'Error uploading private message image!')
                return redirect('private_messages')
            messages.success(request, 'Message sent successfully!')
            return redirect('private_messages')
        for error in form.errors.values():
            messages.error(request, error[0])
        return redirect('private_messages')

    visible = (
        private_message_queryset()
        .filter(Q(sender=request.user) | Q(receiver=request.user))
        .exclude(hidden_from=request.user)
        .order_by('-id')
    )
    PrivateMessage.objects.filter(receiver=request.user, read=False).exclude(
        hidden_from=request.user
    ).update(read=True)

    return render(
        request,
        'private_messages.html',
        {
            'posts': visible,
            'form': PrivateMessageForm(user=request.user),
            'community_users': _community_users(exclude_user=request.user),
        },
    )


@ensure_csrf_cookie
@require_http_methods(['GET', 'HEAD', 'POST'])
def api_private_messages(request):
    if not request.user.is_authenticated:
        return JsonResponse({'error': 'unauthorized'}, status=401)

    if request.method == 'GET':
        items = []
        qs = (
            private_message_queryset()
            .filter(Q(sender=request.user) | Q(receiver=request.user))
            .exclude(hidden_from=request.user)
            .order_by('-id')
        )
        for pm in qs:
            items.append(serialize_private_message(pm))
        since_id = request.GET.get('since_id')
        if since_id is not None:
            try:
                since_id = int(since_id)
                items = [item for item in items if item['id'] > since_id]
            except (TypeError, ValueError):
                pass
        return JsonResponse(items, safe=False)

    try:
        data = json.loads(request.body.decode('utf-8') or '{}')
    except (json.JSONDecodeError, UnicodeDecodeError):
        data = {}
    receiver_name = (data.get('receiver') or '').strip()
    text = normalize_newlines(data.get('message') or '').strip()
    hide_from = data.get('hide_from', []) or []

    if not receiver_name or not text:
        return JsonResponse({'error': 'receiver and message required'}, status=400)
    if receiver_name == request.user.username:
        return JsonResponse({'error': 'cannot send message to yourself'}, status=400)
    receiver = User.objects.filter(username=receiver_name).first()
    if not receiver:
        return JsonResponse({'error': 'user not found'}, status=404)

    try:
        pm = PrivateMessage.objects.create(
            sender=request.user,
            receiver=receiver,
            text=text,
            read=False,
        )
        hidden_users = User.objects.filter(username__in=hide_from)
        if hidden_users:
            pm.hidden_from.set(hidden_users)
        return JsonResponse({'status': 'success', 'message': 'Message sent'}, status=201)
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
        return redirect('home')
    if not form.is_valid():
        for error in form.errors.values():
            messages.error(request, error[0])
        return redirect('home')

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
        return redirect('home')
    messages.success(request, 'Message posted successfully!')
    return redirect('home')


@login_required
@require_POST
def like_message(request, pk):
    msg = get_object_or_404(Message, pk=pk)
    if msg.hidden_from.filter(pk=request.user.pk).exists():
        messages.error(request, 'You cannot like a message hidden from you!')
        return redirect('home')
    if msg.liked_by.filter(pk=request.user.pk).exists():
        msg.liked_by.remove(request.user)
        messages.info(request, 'Message unliked!')
    else:
        msg.liked_by.add(request.user)
        messages.success(request, 'Message liked!')
    return redirect('home')


@login_required
@require_POST
def favorite_message(request, pk):
    msg = get_object_or_404(Message, pk=pk)
    if request.user.favorite_messages.filter(pk=msg.pk).exists():
        messages.info(request, 'Message is already in favorites!')
    else:
        request.user.favorite_messages.add(msg)
        messages.success(request, 'Message added to favorites!')
    return redirect('home')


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
    source = request.GET.get('source', 'home')
    if request.user.favorite_messages.filter(pk=msg.pk).exists():
        request.user.favorite_messages.remove(msg)
        messages.success(request, 'Message removed from favorites!')
    else:
        messages.info(request, 'Message was not in favorites!')
    if source == 'favorites':
        return redirect('favorites')
    return redirect(request.META.get('HTTP_REFERER') or 'home')


@login_required
@require_POST
def reply(request, pk):
    msg = get_object_or_404(Message, pk=pk)
    form = ReplyForm(request.POST)
    if not form.is_valid():
        for error in form.errors.values():
            messages.error(request, error[0])
        return redirect('home')
    Reply.objects.create(message=msg, author=request.user, text=form.cleaned_data['text'])
    messages.success(request, 'Reply posted successfully!')
    return redirect('home')


@login_required
@require_POST
def delete_message(request, pk):
    msg = get_object_or_404(Message, pk=pk)
    if msg.author_id != request.user.id and not request.user.is_staff:
        messages.error(request, 'You can only delete your own messages!')
        return redirect('home')
    msg.delete()
    messages.success(request, 'Message deleted successfully!')
    return redirect('home')


@login_required
@require_http_methods(['GET', 'HEAD', 'POST'])
def edit_message(request, pk):
    msg = get_object_or_404(message_queryset(), pk=pk)
    if msg.author_id != request.user.id:
        messages.error(request, 'You can only edit your own messages!')
        return redirect('home')
    form = EditMessageForm(request.POST or None, initial={'text': msg.text})
    if request.method == 'POST':
        if form.is_valid():
            msg.text = form.cleaned_data['text']
            msg.save(update_fields=['text'])
            messages.success(request, 'Message edited successfully!')
            return redirect('home')
        messages.error(request, 'Message cannot be empty!')
        return redirect('home')
    return render(
        request,
        'edit_message.html',
        {'message': msg, 'form': form},
    )


@login_required
@require_POST
def delete_reply(request, pk):
    reply_obj = get_object_or_404(Reply.objects.select_related('author'), pk=pk)
    if reply_obj.author_id != request.user.id and not request.user.is_staff:
        messages.error(request, 'You can only delete your own replies!')
        return redirect('home')
    reply_obj.delete()
    messages.success(request, 'Reply deleted successfully!')
    return redirect(request.META.get('HTTP_REFERER') or 'home')


@login_required
@require_http_methods(['GET', 'HEAD', 'POST'])
def edit_reply(request, pk):
    reply_obj = get_object_or_404(Reply.objects.select_related('author', 'message'), pk=pk)
    if reply_obj.author_id != request.user.id:
        messages.error(request, 'You can only edit your own replies!')
        return redirect('home')
    form = EditReplyForm(request.POST or None, initial={'text': reply_obj.text})
    if request.method == 'POST':
        if form.is_valid():
            reply_obj.text = form.cleaned_data['text']
            reply_obj.save(update_fields=['text'])
            messages.success(request, 'Reply edited successfully!')
            return redirect(request.META.get('HTTP_REFERER') or 'home')
        messages.error(request, 'Reply cannot be empty!')
        return redirect(request.META.get('HTTP_REFERER') or 'home')
    return render(
        request,
        'edit_reply.html',
        {
            'reply': reply_obj,
            'form': form,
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
        return redirect(request.META.get('HTTP_REFERER') or 'users_directory')
    target = get_object_or_404(User, username=username)
    request.user.following.add(target)
    messages.success(request, f'You are now following {username}!')
    return redirect(request.META.get('HTTP_REFERER') or 'users_directory')


@login_required
@require_POST
def unfollow_user(request, username):
    target = get_object_or_404(User, username=username)
    request.user.following.remove(target)
    messages.success(request, f'You have unfollowed {username}.')
    return redirect(request.META.get('HTTP_REFERER') or 'users_directory')


def page_not_found(request, exception):
    return render(request, '404.html', status=404)
