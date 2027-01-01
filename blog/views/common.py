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

from ..constants import PRIVATE_MESSAGE_MAX_LENGTH
from ..forms import (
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
from ..helpers import (
    active_community_users,
    attach_quoted_embeds,
    blocked_peer_ids,
    cleanup_unused_hashtags,
    clear_notifications,
    clear_request_cache,
    community_user_or_none,
    conversation_muted_ids,
    conversation_pinned_ids,
    conversations_for,
    feed_messages_for,
    is_blocked_between,
    is_muted,
    mark_thread_read,
    media_access_for,
    message_is_visible,
    normalize_newlines,
    notify,
    notify_post_mentions,
    notify_reply_activity,
    paginate_queryset,
    quote_target_for,
    redirect_back,
    resolve_message_receiver,
    safe_back_url,
    search_private_messages,
    serialize_conversation,
    serialize_private_message,
    serialize_shared_post,
    sync_message_tags_and_mentions,
    sync_reply_tags_and_mentions,
    thread_queryset,
    unread_count_for,
    visible_follow_users,
    visible_like_count,
    visible_message_queryset,
    visible_messages_for,
    visible_notifications_for,
    visible_replies_queryset,
    visible_shared_post_ids,
)
from ..models import (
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
    delete_stored_file,
    schedule_file_deletion,
)
from ..ratelimit import is_rate_limited, ratelimit, too_many_response
from ..uploads import normalize_image_list

logger = logging.getLogger('blog.views')

VIEW_METHODS = ['GET', 'HEAD', 'POST']
PM_SEARCH_MAX_LENGTH = 100

RECEIPT_IDS_MAX = 200

def _flash_form_errors(request, form):
    seen = set()
    for errors in form.errors.values():
        for error in errors:
            text = str(error)
            if text not in seen:
                seen.add(text)
                messages.error(request, text)

def _save_new_images(image_model, fk_name, parent, normalized_images, saved_files):
    for cf in normalized_images:
        obj = image_model(**{fk_name: parent})
        obj.image.save(cf.name, cf, save=False)
        saved_files.append((obj.image.storage, obj.image.name))
        obj.save(force_insert=True)

def _cleanup_saved_files(saved_files):
    for storage, name in saved_files:
        delete_stored_file(storage, name)

def _visible_message_or_404(user, pk):
    return get_object_or_404(
        visible_message_queryset(user).select_related('author'),
        pk=pk,
    )

def _visible_reply(user, pk):
    reply_obj = visible_replies_queryset(user).select_related('message', 'author').filter(pk=pk).first()
    if reply_obj is None:
        return None
    if not message_is_visible(user, reply_obj.message_id):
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

def _prepare_posts(posts, user):
    from ..helpers import attach_reply_threads
    attach_quoted_embeds(posts, user)
    attach_reply_threads(posts)
    return posts

