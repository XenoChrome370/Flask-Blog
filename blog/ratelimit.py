from functools import wraps

from django.conf import settings
from django.core.cache import cache
from django.http import HttpResponse, JsonResponse

TOO_MANY_MESSAGE = 'Too many requests. Please try again later.'


def _client_ip(request):
    if getattr(settings, 'TRUST_PROXY_CLIENT_IP', False):
        forwarded = (request.META.get('HTTP_X_FORWARDED_FOR') or '').split(',')[0].strip()
        if forwarded:
            return forwarded
    return request.META.get('REMOTE_ADDR') or 'unknown'


def client_rate_key(request, scope, extra=''):
    parts = [scope, _client_ip(request)]
    user = getattr(request, 'user', None)
    if user is not None and getattr(user, 'is_authenticated', False):
        parts.append(f'u{user.pk}')
    if extra:
        parts.append(extra.lower())
    return 'ratelimit:' + ':'.join(parts)


def is_rate_limited(request, scope, extra=''):
    limit, window_seconds = settings.RATE_LIMITS[scope]
    key = client_rate_key(request, scope, extra)
    added = cache.add(key, 1, timeout=window_seconds)
    if added:
        return False
    try:
        count = cache.incr(key)
    except ValueError:
        cache.set(key, 1, timeout=window_seconds)
        return False
    return count > limit


def too_many_response(retry_after=60, request=None):
    if request is not None and (request.path or '').startswith('/api/'):
        response = JsonResponse({'error': TOO_MANY_MESSAGE}, status=429)
    else:
        response = HttpResponse(
            TOO_MANY_MESSAGE,
            status=429,
            content_type='text/plain; charset=utf-8',
        )
    response['Retry-After'] = str(retry_after)
    return response


def ratelimit(scope, extra_from_post=False, methods=('POST',)):
    def decorator(view_func):
        @wraps(view_func)
        def wrapped(request, *args, **kwargs):
            if request.method in methods:
                extra = ''
                if extra_from_post:
                    extra = (request.POST.get('username') or '')[:150]
                if is_rate_limited(request, scope, extra=extra):
                    _, window_seconds = settings.RATE_LIMITS[scope]
                    return too_many_response(retry_after=window_seconds, request=request)
            return view_func(request, *args, **kwargs)

        return wrapped

    return decorator
