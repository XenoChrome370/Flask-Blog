from django.contrib import messages
from django.contrib.auth import logout
from django.http import JsonResponse
from django.shortcuts import redirect
from django.urls import reverse

from .helpers import begin_request_cache, end_request_cache


class RequestCacheMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        token = begin_request_cache()
        try:
            return self.get_response(request)
        finally:
            end_request_cache(token)


class BannedUserMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, 'user', None)
        if user is not None and user.is_authenticated and getattr(user, 'banned', False):
            path = request.path or ''
            logout(request)
            messages.error(request, 'Your account has been banned. Please contact an administrator.')
            if path.startswith('/api/'):
                return JsonResponse({'error': 'unauthorized'}, status=401)
            login_url = reverse('login')
            if path != login_url:
                return redirect('login')
        return self.get_response(request)


class ContentSecurityPolicyMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        path = request.path or ''
        if path.startswith('/admin/'):
            return response
        policy = (
            "default-src 'self'; "
            "script-src 'self'; "
            "style-src 'self'; "
            "img-src 'self' data:; "
            "font-src 'self'; "
            "connect-src 'self'; "
            "media-src 'self'; "
            "object-src 'none'; "
            "base-uri 'self'; "
            "form-action 'self'; "
            "frame-ancestors 'none'"
        )
        response.setdefault('Content-Security-Policy', policy)
        return response
