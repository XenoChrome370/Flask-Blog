from django.contrib import messages
from django.contrib.auth import logout
from django.shortcuts import redirect
from django.urls import reverse


class BannedUserMiddleware:
    """Log out banned users on any request, matching the Flask session check."""

    SKIP_PREFIXES = ('/static/', '/uploads/')

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        path = request.path or ''
        if path.startswith(self.SKIP_PREFIXES):
            return self.get_response(request)

        user = getattr(request, 'user', None)
        if user is not None and user.is_authenticated and getattr(user, 'banned', False):
            logout(request)
            messages.error(request, 'Your account has been banned. Please contact an administrator.')
            login_url = reverse('login')
            if path != login_url:
                return redirect('login')
        return self.get_response(request)
