from .common import *  # noqa: F403


@login_required
@require_http_methods(['GET', 'HEAD'])
def serve_protected_media(request, path):
    relative_name = (path or '').lstrip('/')
    if not relative_name:
        raise Http404('File not found')
    try:
        full_path = safe_join(str(settings.MEDIA_ROOT), relative_name)
    except ValueError:
        raise Http404('File not found')
    allowed, cache_control = media_access_for(request.user, relative_name)
    if not allowed:
        raise Http404('File not found')
    try:
        handle = open(full_path, 'rb')
    except OSError:
        raise Http404('File not found')
    content_type, encoding = mimetypes.guess_type(full_path)
    response = FileResponse(handle, content_type=content_type or 'application/octet-stream')
    if encoding:
        response['Content-Encoding'] = encoding
    response['Cache-Control'] = cache_control or 'private, no-store'
    response['X-Content-Type-Options'] = 'nosniff'
    return response

@require_http_methods(['GET', 'HEAD'])
def web_manifest(request):
    manifest = {
        'name': 'Message Board',
        'short_name': 'Message Board',
        'description': 'Community conversations, stories, and private chats.',
        'start_url': '/',
        'scope': '/',
        'display': 'standalone',
        'background_color': '#070707',
        'theme_color': '#070707',
        'icons': [
            {
                'src': staticfiles_storage.url('icon.png'),
                'sizes': '512x512',
                'type': 'image/png',
                'purpose': 'any',
            },
            {
                'src': staticfiles_storage.url('icons/icon-192.png'),
                'sizes': '192x192',
                'type': 'image/png',
                'purpose': 'any',
            },
            {
                'src': staticfiles_storage.url('icons/icon-maskable-192.png'),
                'sizes': '192x192',
                'type': 'image/png',
                'purpose': 'maskable',
            },
            {
                'src': staticfiles_storage.url('icons/icon-maskable-512.png'),
                'sizes': '512x512',
                'type': 'image/png',
                'purpose': 'maskable',
            },
        ],
    }
    response = HttpResponse(
        json.dumps(manifest, indent=2),
        content_type='application/manifest+json',
    )
    response['Cache-Control'] = 'public, max-age=3600'
    return response

@require_http_methods(['GET', 'HEAD'])
def favicon_redirect(request):
    return redirect(staticfiles_storage.url('favicon.ico'))

