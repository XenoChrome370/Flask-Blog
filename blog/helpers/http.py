from ._base import *  # noqa: F403


def safe_back_url(request, fallback='home'):
    candidate = (
        request.POST.get('next')
        or request.GET.get('next')
        or request.META.get('HTTP_REFERER')
    )
    if candidate and url_has_allowed_host_and_scheme(
        candidate,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ) and urlsplit(candidate).path != request.path:
        return candidate
    if fallback.startswith('/'):
        return fallback
    return reverse(fallback)

def redirect_back(request, fallback='home'):
    return redirect(safe_back_url(request, fallback=fallback))

def paginate_queryset(request, queryset, per_page):
    paginator = Paginator(queryset, per_page)
    return paginator.get_page(request.GET.get('page'))

