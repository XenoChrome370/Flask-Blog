from .helpers import unread_count_for


def blog_context(request):
    user = getattr(request, 'user', None)
    return {
        'unread_count': unread_count_for(user),
    }
