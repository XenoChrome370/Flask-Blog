from .common import *  # noqa: F403


class ThrottledPasswordResetView(auth_views.PasswordResetView):
    form_class = StyledPasswordResetForm
    email_template_name = 'registration/password_reset_email.txt'

    def post(self, request, *args, **kwargs):
        if is_rate_limited(request, 'password_reset'):
            return too_many_response(settings.RATE_LIMITS['password_reset'][1])
        return super().post(request, *args, **kwargs)

class ThrottledPasswordResetConfirmView(auth_views.PasswordResetConfirmView):
    form_class = StyledSetPasswordForm

def _permanent_login(request, user):
    login(request, user)
    request.session.set_expiry(settings.SESSION_COOKIE_AGE)

def _safe_login_redirect(request):
    candidate = request.POST.get('next') or request.GET.get('next')
    if candidate and url_has_allowed_host_and_scheme(
        candidate,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return redirect(candidate)
    return redirect('home')

@require_http_methods(VIEW_METHODS)
@ratelimit('signup')
def signup(request):
    if request.user.is_authenticated:
        return redirect('home')
    form = SignUpForm(request.POST if request.method == 'POST' else None)
    if request.method == 'POST' and form.is_valid():
        user = form.save()
        _permanent_login(request, user)
        messages.success(request, 'Sign-up successful! You are now logged in.')
        return redirect('home')
    return render(request, 'signup.html', {'form': form})

@require_http_methods(VIEW_METHODS)
@ratelimit('login', extra_from_post=True)
def login_view(request):
    if request.user.is_authenticated:
        return redirect('home')

    next_value = request.POST.get('next') or request.GET.get('next') or ''
    form = LoginForm(request, data=request.POST if request.method == 'POST' else None)
    if request.method == 'POST' and form.is_valid():
        _permanent_login(request, form.get_user())
        messages.success(request, 'Login successful!')
        return _safe_login_redirect(request)
    return render(request, 'login.html', {'form': form, 'next': next_value})

@require_POST
def logout_view(request):
    logout(request)
    messages.success(request, 'You have been logged out.')
    return redirect('login')

@login_required
@require_http_methods(VIEW_METHODS)
@ratelimit('login')
def change_password(request):
    form = UserPasswordChangeForm(
        request.user,
        request.POST if request.method == 'POST' else None,
    )
    if request.method == 'POST' and form.is_valid():
        user = form.save()
        update_session_auth_hash(request, user)
        messages.success(request, 'Password changed successfully!')
        return redirect('home')
    return render(request, 'change_password.html', {'form': form})

@login_required
@require_http_methods(VIEW_METHODS)
@ratelimit('login')
def delete_account(request):
    form = DeleteAccountForm(request.user, request.POST if request.method == 'POST' else None)
    if request.method == 'POST' and form.is_valid():
        user = request.user
        logout(request)
        user.delete()
        messages.success(request, 'Your account has been deleted.')
        return redirect('login')
    return render(request, 'delete_account.html', {'form': form})

def about(request):
    return render(request, 'about.html')

def page_not_found(request, exception):
    return render(request, '404.html', status=404)

