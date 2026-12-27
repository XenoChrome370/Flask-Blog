from .helpers import build_users_map, unread_count_for


def blog_context(request):
    user = getattr(request, 'user', None)
    return {
        'unread_count': unread_count_for(user),
        'users': build_users_map(),
        'is_logged_in': bool(user and user.is_authenticated),
    }
