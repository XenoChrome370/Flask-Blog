import json
import os

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.db.models import Q
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_http_methods, require_POST

from .helpers import (
    allowed_file,
    build_users_map,
    check_message,
    delete_upload,
    ensure_upload_folder,
    message_queryset,
    normalize_newlines,
    private_message_queryset,
    profile_image_url,
    save_uploaded_file,
    serialize_message,
    serialize_private_message,
    user_namespace,
)
from .models import Message, PrivateMessage, Reply, User


def _require_login(request):
    if not request.user.is_authenticated:
        return redirect('login')
    return None


def _is_admin(request):
    return bool(request.session.get('is_admin'))


def _admin_guard(request):
    if not _is_admin(request):
        messages.error(request, 'Access denied: admin only.')
        return redirect('admin_panel')
    return None


def _permanent_login(request, user):
    login(request, user)
    request.session.set_expiry(60 * 60 * 24 * 7)


def _get_message_or_none(message_id):
    try:
        return message_queryset().get(pk=message_id)
    except Message.DoesNotExist:
        return None


def _collect_uploads(request, field_name):
    filenames = []
    files = request.FILES.getlist(field_name)
    for uploaded in files:
        if not uploaded or not uploaded.name:
            continue
        if not allowed_file(uploaded.name):
            return None, 'Invalid file type. Only PNG, JPG, JPEG, and GIF files are allowed.'
        try:
            filenames.append(save_uploaded_file(uploaded))
        except OSError:
            return None, 'Error uploading image!'
    return filenames, None


@require_http_methods(['GET', 'HEAD'])
def uploaded_file(request, filename):
    if not filename or '/' in filename or '\\' in filename or filename in ('.', '..'):
        raise Http404()
    ensure_upload_folder()
    path = os.path.join(settings.MEDIA_ROOT, filename)
    if not os.path.isfile(path):
        legacy_path = os.path.join(settings.BASE_DIR, 'static', 'uploads', filename)
        if os.path.isfile(legacy_path):
            path = legacy_path
        else:
            raise Http404()
    return FileResponse(open(path, 'rb'))


def home(request):
    if not request.user.is_authenticated:
        return redirect('login')

    username = request.user.username
    qs = message_queryset().exclude(hidden_from=request.user).order_by('-timestamp', '-id')
    messages_with_indices = [
        {'message': serialize_message(msg), 'index': msg.id}
        for msg in qs
    ]
    return render(
        request,
        'index.html',
        {
            'messages_with_indices': messages_with_indices,
            'username': username,
        },
    )


@require_http_methods(['GET', 'HEAD', 'POST'])
def signup(request):
    if request.method == 'POST':
        username = request.POST.get('username', '')
        password = request.POST.get('password', '')
        if User.objects.filter(username=username).exists():
            messages.error(request, 'Username already exists!')
        else:
            user = User.objects.create_user(username=username, password=password)
            _permanent_login(request, user)
            messages.success(request, 'Sign-up successful! You are now logged in.')
            return redirect('home')
    return render(request, 'signup.html')


@require_http_methods(['GET', 'HEAD', 'POST'])
def login_view(request):
    if request.user.is_authenticated:
        messages.error(request, 'You are already logged in!')
        return redirect('home')

    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        password = request.POST.get('password', '').strip()
        user = User.objects.filter(username=username).first()
        if user and user.banned:
            messages.error(request, 'Your account has been banned. Please contact an administrator.')
            return render(request, 'login.html')
        if user:
            authenticated = authenticate(request, username=username, password=password)
            if authenticated is not None:
                _permanent_login(request, authenticated)
                messages.success(request, 'Login successful!')
                return redirect('home')
        messages.error(request, 'Invalid username or password!')
        return render(request, 'login.html')

    return render(request, 'login.html')


def logout_view(request):
    logout(request)
    messages.success(request, 'You have been logged out.')
    return redirect('login')


def profile(request, username):
    profile_user = User.objects.filter(username=username).prefetch_related(
        'follower_users', 'following', 'favorite_messages'
    ).first()
    user_messages = []
    if profile_user:
        qs = message_queryset().filter(author=profile_user).order_by('-timestamp', '-id')
        user_messages = [serialize_message(msg) for msg in qs]
    notifications = []
    if profile_user:
        mentioned = message_queryset().filter(text__contains=username)
        notifications = [
            f'You were mentioned by {msg.author.username} in a message!'
            for msg in mentioned
        ]
    profile_image = profile_image_url(
        username,
        profile_user.profile_picture if profile_user else '',
    )
    users_map = build_users_map()
    if username not in users_map:
        users_map[username] = user_namespace(
            User(username=username, bio='', profile_picture='')
        ) if profile_user is None else user_namespace(profile_user)
        if profile_user is None:
            users_map[username].followers = []
            users_map[username].following = []
            users_map[username].favorites = []
    return render(
        request,
        'profile.html',
        {
            'username': username,
            'posts': user_messages,
            'notifications': notifications,
            'profile_image': profile_image,
        },
    )


def view_hashtag(request, tag):
    search_tag = f'#{tag.lower()}'
    qs = message_queryset().order_by('timestamp', 'id')
    hashtag_messages = [
        serialize_message(msg)
        for msg in qs
        if search_tag in (msg.text or '').lower()
    ]
    hashtag_messages.reverse()
    return render(
        request,
        'hashtag.html',
        {
            'tag': tag,
            'posts': hashtag_messages,
        },
    )


@require_http_methods(['GET', 'HEAD', 'POST'])
def change_password(request):
    redirect_login = _require_login(request)
    if redirect_login:
        return redirect_login
    if request.method == 'POST':
        old_password = request.POST.get('old_password', '')
        new_password = request.POST.get('new_password', '')
        if request.user.check_password(old_password):
            request.user.set_password(new_password)
            request.user.save(update_fields=['password'])
            update_session_auth_hash(request, request.user)
            messages.success(request, 'Password changed successfully!')
            return redirect('home')
        messages.error(request, 'Incorrect old password!')
    return render(request, 'change_password.html')


@ensure_csrf_cookie
@require_http_methods(['GET', 'HEAD', 'POST'])
def private_messages_view(request):
    redirect_login = _require_login(request)
    if redirect_login:
        return redirect_login

    if request.method == 'POST':
        receiver_name = request.POST.get('receiver', '').strip()
        text = normalize_newlines(request.POST.get('message', '')).strip()
        sender = request.user
        if receiver_name == sender.username:
            messages.error(request, 'You cannot send a message to yourself!')
        else:
            receiver = User.objects.filter(username=receiver_name).first()
            if receiver:
                filenames, error = _collect_uploads(request, 'pm_images')
                if error:
                    if 'Invalid file type' in error:
                        messages.error(request, 'Invalid file type for private message image.')
                    else:
                        messages.error(request, 'Error uploading private message image!')
                    return redirect('private_messages')
                hide_list = request.POST.getlist('hide_from[]') or request.POST.getlist('hide_from')
                pm = PrivateMessage.objects.create(
                    sender=sender,
                    receiver=receiver,
                    text=text,
                    images=filenames or [],
                    read=False,
                )
                hidden_users = User.objects.filter(username__in=hide_list)
                if hidden_users:
                    pm.hidden_from.set(hidden_users)
                messages.success(request, 'Message sent successfully!')
            else:
                messages.error(request, 'User not found!')

    visible = []
    for pm in private_message_queryset().filter(
        Q(sender=request.user) | Q(receiver=request.user)
    ).order_by('-id'):
        data = serialize_private_message(pm)
        if request.user.username in data['hidden_from']:
            continue
        visible.append(data)

    unread = PrivateMessage.objects.filter(receiver=request.user, read=False)
    for pm in unread.prefetch_related('hidden_from'):
        hidden = [u.username for u in pm.hidden_from.all()]
        if request.user.username in hidden:
            continue
        pm.read = True
        pm.save(update_fields=['read'])

    return render(request, 'private_messages.html', {'posts': visible})


@ensure_csrf_cookie
@require_http_methods(['GET', 'HEAD', 'POST'])
def api_private_messages(request):
    if not request.user.is_authenticated:
        return JsonResponse({'error': 'unauthorized'}, status=401)

    username = request.user.username

    if request.method == 'GET':
        items = []
        qs = private_message_queryset().filter(
            Q(sender=request.user) | Q(receiver=request.user)
        ).order_by('-id')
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
    if receiver_name == username:
        return JsonResponse({'error': 'cannot send message to yourself'}, status=400)
    receiver = User.objects.filter(username=receiver_name).first()
    if not receiver:
        return JsonResponse({'error': 'user not found'}, status=404)

    try:
        pm = PrivateMessage.objects.create(
            sender=request.user,
            receiver=receiver,
            text=text,
            images=[],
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


@require_http_methods(['GET', 'HEAD', 'POST'])
def admin_panel(request):
    if _is_admin(request):
        users_list = [
            {
                'username': user.username,
                'profile_picture': user.profile_picture,
                'bio': user.bio,
                'banned': user.banned,
            }
            for user in User.objects.all().order_by('username')
        ]
        return render(request, 'admin.html', {'users_list': users_list})

    if request.method == 'POST':
        password = request.POST.get('admin_password', '')
        if password == settings.ADMIN_PASSWORD:
            request.session['is_admin'] = True
            messages.success(request, 'Admin access granted.')
            users_list = [
                {
                    'username': user.username,
                    'profile_picture': user.profile_picture,
                    'bio': user.bio,
                    'banned': user.banned,
                }
                for user in User.objects.all().order_by('username')
            ]
            return render(request, 'admin.html', {'users_list': users_list})
        messages.error(request, 'Incorrect admin password.')

    return render(request, 'admin_login.html')


def admin_logout(request):
    request.session.pop('is_admin', None)
    messages.success(request, 'Admin logged out.')
    return redirect('home')


def admin_messages(request):
    denied = _admin_guard(request)
    if denied:
        return denied
    indexed = [
        (msg.id, serialize_message(msg))
        for msg in message_queryset().order_by('id')
    ]
    return render(request, 'admin_messages.html', {'indexed_messages': indexed})


@require_POST
def admin_delete_message(request, message_index):
    denied = _admin_guard(request)
    if denied:
        return denied
    msg = _get_message_or_none(message_index)
    if msg:
        for fname in msg.image_filenames or []:
            delete_upload(fname)
        msg.delete()
        messages.success(request, 'Message deleted.')
    else:
        messages.error(request, 'Invalid message index.')
    return redirect('admin_messages')


@require_POST
def admin_delete_reply(request, message_index, reply_index):
    denied = _admin_guard(request)
    if denied:
        return denied
    msg = _get_message_or_none(message_index)
    if not msg:
        messages.error(request, 'Invalid message index.')
        return redirect('admin_messages')
    replies = list(msg.replies.all())
    if 0 <= reply_index < len(replies):
        replies[reply_index].delete()
        messages.success(request, 'Reply deleted.')
    else:
        messages.error(request, 'Invalid reply index.')
    return redirect('admin_messages')


def admin_private_messages(request):
    denied = _admin_guard(request)
    if denied:
        return denied
    indexed = [
        (pm.id, serialize_private_message(pm))
        for pm in private_message_queryset().order_by('id')
    ]
    return render(request, 'admin_private_messages.html', {'private_messages': indexed})


@require_POST
def admin_delete_private(request, pm_index):
    denied = _admin_guard(request)
    if denied:
        return denied
    pm = PrivateMessage.objects.filter(pk=pm_index).first()
    if pm:
        for fname in pm.images or []:
            delete_upload(fname)
        pm.delete()
        messages.success(request, 'Private message deleted.')
    else:
        messages.error(request, 'Invalid private message index.')
    return redirect('admin_private_messages')


@require_POST
def admin_delete_user(request, username_to_delete):
    denied = _admin_guard(request)
    if denied:
        return denied
    if username_to_delete == 'admin':
        messages.error(request, 'Cannot delete admin account.')
        return redirect('admin_panel')
    user = User.objects.filter(username=username_to_delete).first()
    if not user:
        messages.error(request, f'User {username_to_delete} could not be deleted or does not exist.')
        return redirect('admin_panel')
    for msg in user.messages.all():
        for fname in msg.image_filenames or []:
            delete_upload(fname)
    if user.profile_picture:
        delete_upload(user.profile_picture)
    user.delete()
    messages.success(request, f'User {username_to_delete} deleted successfully.')
    return redirect('admin_panel')


@require_POST
def admin_ban_user(request, username_to_ban):
    denied = _admin_guard(request)
    if denied:
        return denied
    if username_to_ban == 'admin':
        messages.error(request, 'Cannot ban admin account.')
        return redirect('admin_panel')
    user = User.objects.filter(username=username_to_ban).first()
    if not user:
        messages.error(request, f'User {username_to_ban} not found.')
        return redirect('admin_panel')
    user.banned = True
    user.save(update_fields=['banned'])
    if request.user.is_authenticated and request.user.username == username_to_ban:
        logout(request)
    messages.success(request, f'User {username_to_ban} has been banned.')
    return redirect('admin_panel')


@require_POST
def admin_unban_user(request, username_to_unban):
    denied = _admin_guard(request)
    if denied:
        return denied
    user = User.objects.filter(username=username_to_unban).first()
    if not user:
        messages.error(request, f'User {username_to_unban} not found.')
        return redirect('admin_panel')
    user.banned = False
    user.save(update_fields=['banned'])
    messages.success(request, f'User {username_to_unban} has been unbanned.')
    return redirect('admin_panel')


@require_POST
def post_message(request):
    redirect_login = _require_login(request)
    if redirect_login:
        return redirect_login

    text = normalize_newlines(request.POST.get('message', ''))
    filenames, error = _collect_uploads(request, 'images')
    if error:
        messages.error(request, error)
        return redirect('home')
    if not check_message(request, text):
        return redirect('home')

    msg = Message.objects.create(
        author=request.user,
        text=text,
        image_filenames=filenames or [],
    )
    hidden_names = request.POST.getlist('hidden_from')
    hidden_users = User.objects.filter(username__in=hidden_names).exclude(pk=request.user.pk)
    if hidden_users:
        msg.hidden_from.set(hidden_users)
    messages.success(request, 'Message posted successfully!')
    return redirect('home')


@require_POST
def like_message(request, message_index):
    if not request.user.is_authenticated:
        messages.error(request, 'Please log in to like messages.')
        return redirect('login')
    msg = _get_message_or_none(message_index)
    if not msg:
        messages.error(request, 'Invalid message!')
        return redirect('home')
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


@require_POST
def favorite_message(request, message_index):
    if not request.user.is_authenticated:
        return redirect('home')
    msg = Message.objects.filter(pk=message_index).first()
    if not msg:
        return redirect('home')
    if request.user.favorite_messages.filter(pk=msg.pk).exists():
        messages.info(request, 'Message is already in favorites!')
    else:
        request.user.favorite_messages.add(msg)
        messages.success(request, 'Message added to favorites!')
    return redirect('home')


def favorites(request):
    redirect_login = _require_login(request)
    if redirect_login:
        return redirect_login
    qs = message_queryset().filter(favorited_by=request.user).order_by('id')
    favorite_posts = [serialize_message(msg) for msg in qs]
    indices = [msg.id for msg in favorite_posts]
    return render(
        request,
        'favorites.html',
        {
            'posts': favorite_posts,
            'username': request.user.username,
            'indices': indices,
        },
    )


@require_POST
def unfavorite_message(request, message_index):
    redirect_login = _require_login(request)
    if redirect_login:
        return redirect_login
    msg = Message.objects.filter(pk=message_index).first()
    source = request.GET.get('source', 'home')
    if msg and request.user.favorite_messages.filter(pk=msg.pk).exists():
        request.user.favorite_messages.remove(msg)
        messages.success(request, 'Message removed from favorites!')
    else:
        messages.info(request, 'Message was not in favorites!')
    if source == 'favorites':
        return redirect('favorites')
    return redirect(request.META.get('HTTP_REFERER') or 'home')


@require_POST
def reply(request, message_index):
    if not request.user.is_authenticated:
        messages.error(request, 'Please log in to reply.')
        return redirect('login')
    msg = _get_message_or_none(message_index)
    if not msg:
        messages.error(request, 'Invalid message index!')
        return redirect('home')
    reply_text = normalize_newlines(request.POST.get('reply', '')).strip()
    if not check_message(request, reply_text):
        return redirect('home')
    Reply.objects.create(message=msg, author=request.user, text=reply_text)
    messages.success(request, 'Reply posted successfully!')
    return redirect('home')


@require_POST
def delete_message(request, message_index):
    if not request.user.is_authenticated:
        messages.error(request, 'Please log in to delete messages.')
        return redirect('login')
    msg = _get_message_or_none(message_index)
    if not msg:
        messages.error(request, 'Invalid message!')
        return redirect('home')
    if msg.author_id != request.user.id and request.user.username != 'admin':
        messages.error(request, 'You can only delete your own messages!')
        return redirect('home')
    for fname in msg.image_filenames or []:
        delete_upload(fname)
    msg.delete()
    messages.success(request, 'Message deleted successfully!')
    return redirect('home')


@require_http_methods(['GET', 'HEAD', 'POST'])
def edit_message(request, message_index):
    if not request.user.is_authenticated:
        messages.error(request, 'Please log in to edit messages.')
        return redirect('login')
    msg = _get_message_or_none(message_index)
    if not msg:
        messages.error(request, 'Invalid message!')
        return redirect('home')
    if msg.author_id != request.user.id:
        messages.error(request, 'You can only edit your own messages!')
        return redirect('home')
    if request.method == 'POST':
        new_text = normalize_newlines(request.POST.get('message', ''))
        if not new_text:
            messages.error(request, 'Message cannot be empty!')
            return redirect('home')
        msg.text = new_text
        msg.save(update_fields=['text'])
        messages.success(request, 'Message edited successfully!')
        return redirect('home')
    return render(
        request,
        'edit_message.html',
        {'message': serialize_message(msg), 'message_index': msg.id},
    )


@require_POST
def delete_reply(request, message_index, reply_index):
    if not request.user.is_authenticated:
        messages.error(request, 'Please log in to delete replies.')
        return redirect('login')
    msg = _get_message_or_none(message_index)
    if not msg:
        messages.error(request, 'Invalid message!')
        return redirect('home')
    replies = list(msg.replies.all())
    if reply_index < 0 or reply_index >= len(replies):
        messages.error(request, 'Invalid reply!')
        return redirect('home')
    reply_obj = replies[reply_index]
    if reply_obj.author_id != request.user.id:
        messages.error(request, 'You can only delete your own replies!')
        return redirect('home')
    reply_obj.delete()
    messages.success(request, 'Reply deleted successfully!')
    return redirect(request.META.get('HTTP_REFERER') or 'home')


@require_http_methods(['GET', 'HEAD', 'POST'])
def edit_reply(request, message_index, reply_index):
    if not request.user.is_authenticated:
        messages.error(request, 'Please log in to edit replies.')
        return redirect('login')
    msg = _get_message_or_none(message_index)
    if not msg:
        messages.error(request, 'Invalid message!')
        return redirect('home')
    replies = list(msg.replies.select_related('author').all())
    if reply_index < 0 or reply_index >= len(replies):
        messages.error(request, 'Invalid reply!')
        return redirect('home')
    reply_obj = replies[reply_index]
    if reply_obj.author_id != request.user.id:
        messages.error(request, 'You can only edit your own replies!')
        return redirect('home')
    if request.method == 'POST':
        new_reply_text = normalize_newlines(request.POST.get('reply', '')).strip()
        if not new_reply_text:
            messages.error(request, 'Reply cannot be empty!')
            return redirect(request.META.get('HTTP_REFERER') or 'home')
        reply_obj.text = new_reply_text
        reply_obj.save(update_fields=['text'])
        messages.success(request, 'Reply edited successfully!')
        return redirect(request.META.get('HTTP_REFERER') or 'home')
    return render(
        request,
        'edit_reply.html',
        {
            'message_index': msg.id,
            'reply_index': reply_index,
            'reply_content': reply_obj.text,
            'reply_author': reply_obj.author.username,
        },
    )


@require_http_methods(['GET', 'HEAD', 'POST'])
def my_profile(request):
    redirect_login = _require_login(request)
    if redirect_login:
        return redirect_login

    user = request.user
    if request.method == 'POST':
        bio = request.POST.get('bio', '').strip()
        if not check_message(request, bio):
            return redirect('my_profile')
        user.bio = bio

        uploaded = request.FILES.get('profile_picture')
        if uploaded and uploaded.name:
            if not allowed_file(uploaded.name):
                messages.error(request, 'Invalid file type. Only PNG, JPG, JPEG, and GIF files are allowed.')
                return redirect('my_profile')
            extension = uploaded.name.rsplit('.', 1)[1].lower()
            for ext in ('png', 'jpg', 'jpeg', 'gif'):
                delete_upload(f'{user.username}.{ext}')
            filename = f'{user.username}.{extension}'
            try:
                save_uploaded_file(uploaded, filename=filename)
                user.profile_picture = filename
            except OSError:
                messages.error(request, 'Error uploading profile picture!')
                return redirect('my_profile')
        user.save()
        messages.success(request, 'Profile updated successfully!')
        return redirect('my_profile')

    qs = message_queryset().filter(author=user).order_by('-timestamp', '-id')
    user_messages = [serialize_message(msg) for msg in qs]
    profile_image = profile_image_url(user.username, user.profile_picture)
    users_map = build_users_map()
    current = users_map.get(user.username) or user_namespace(user)
    return render(
        request,
        'my_profile.html',
        {
            'profile_user': current,
            'posts': user_messages,
            'profile_image': profile_image,
        },
    )


def users_directory(request):
    redirect_login = _require_login(request)
    if redirect_login:
        return redirect_login
    users_map = build_users_map()
    user_list = sorted(users_map.values(), key=lambda u: len(u.followers), reverse=True)
    return render(
        request,
        'users_directory.html',
        {
            'user_list': user_list,
            'current_user': request.user.username,
        },
    )


@require_POST
def follow_user(request, username):
    if not request.user.is_authenticated:
        messages.error(request, 'Please log in to follow users.')
        return redirect('login')
    if request.user.username == username:
        messages.error(request, 'You cannot follow yourself!')
        return redirect(request.META.get('HTTP_REFERER') or 'users_directory')
    target = User.objects.filter(username=username).first()
    if not target:
        messages.error(request, 'User not found!')
        return redirect(request.META.get('HTTP_REFERER') or 'users_directory')
    request.user.following.add(target)
    messages.success(request, f'You are now following {username}!')
    return redirect(request.META.get('HTTP_REFERER') or 'users_directory')


@require_POST
def unfollow_user(request, username):
    if not request.user.is_authenticated:
        messages.error(request, 'Please log in to unfollow users.')
        return redirect('login')
    target = User.objects.filter(username=username).first()
    if not target:
        messages.error(request, 'User not found!')
        return redirect(request.META.get('HTTP_REFERER') or 'users_directory')
    request.user.following.remove(target)
    messages.success(request, f'You have unfollowed {username}.')
    return redirect(request.META.get('HTTP_REFERER') or 'users_directory')


def page_not_found(request, exception):
    return render(request, '404.html', status=404)
