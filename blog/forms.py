from django import forms
from django.conf import settings
from django.contrib.auth.forms import (
    AuthenticationForm,
    PasswordChangeForm,
    PasswordResetForm,
    SetPasswordForm,
    UserCreationForm,
)
from django.core.exceptions import ValidationError
from django.db.models.fields.files import FieldFile

from .constants import (
    BIO_MAX_LENGTH,
    MESSAGE_MAX_LENGTH,
    PRIVATE_MESSAGE_MAX_LENGTH,
    REPLY_MAX_LENGTH,
    REPORT_REASON_MAX_LENGTH,
)
from .helpers import (
    active_community_users,
    message_validation_error,
    normalize_newlines,
)
from .models import User
from .uploads import normalize_image, normalize_image_list

IMAGE_ACCEPT = 'image/png,image/jpeg,image/gif'


class MultipleFileInput(forms.FileInput):
    allow_multiple_selected = True

    def value_from_datadict(self, data, files, name):
        return files.getlist(name)


class MultipleImageField(forms.Field):
    widget = MultipleFileInput

    def __init__(
        self,
        *,
        max_images_setting='MAX_IMAGES_PER_POST',
        max_dimension_setting='MAX_IMAGE_DIMENSION',
        **kwargs,
    ):
        self.max_images_setting = max_images_setting
        self.max_dimension_setting = max_dimension_setting
        kwargs.setdefault('required', False)
        kwargs.setdefault('label', 'Images')
        super().__init__(**kwargs)
        attrs = {'accept': IMAGE_ACCEPT, 'multiple': True}
        attrs.update(self.widget.attrs)
        self.widget.attrs = attrs

    def clean(self, value):
        if isinstance(value, (list, tuple)):
            raw_files = list(value)
        elif value:
            raw_files = [value]
        else:
            raw_files = []
        files = [f for f in raw_files if f and getattr(f, 'name', '')]
        max_images = getattr(settings, self.max_images_setting)
        if self.required and not files:
            raise ValidationError('Please choose at least one image.')
        return normalize_image_list(
            files,
            max_images=max_images,
            max_dimension=getattr(settings, self.max_dimension_setting),
        )


class SignUpForm(UserCreationForm):
    class Meta:
        model = User
        fields = ('username', 'email')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['email'].required = False
        self.fields['username'].widget.attrs.update({
            'placeholder': 'Choose a username',
            'autocomplete': 'username',
            'autofocus': True,
        })
        self.fields['email'].widget.attrs.update({
            'placeholder': 'Email (optional, for password reset)',
            'autocomplete': 'email',
        })
        self.fields['password1'].widget.attrs.update({
            'placeholder': 'Create a password',
            'autocomplete': 'new-password',
        })
        self.fields['password2'].widget.attrs.update({
            'placeholder': 'Repeat your password',
            'autocomplete': 'new-password',
        })

    def clean_email(self):
        email = (self.cleaned_data.get('email') or '').strip().lower()
        if email and User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError('An account with this email already exists.')
        return email


class LoginForm(AuthenticationForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['username'].widget.attrs.update({
            'placeholder': 'your username',
            'autocomplete': 'username',
            'autofocus': True,
        })
        self.fields['password'].widget.attrs.update({
            'placeholder': 'Enter your password',
            'autocomplete': 'current-password',
        })

    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        if getattr(user, 'banned', False):
            raise forms.ValidationError(
                'Your account has been banned. Please contact an administrator.',
                code='banned',
            )


class StyledPasswordResetForm(PasswordResetForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['email'].widget.attrs.update({
            'placeholder': 'you@example.com',
            'autocomplete': 'email',
            'autofocus': True,
        })


class StyledSetPasswordForm(SetPasswordForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['new_password1'].widget.attrs.update({
            'placeholder': 'New password',
            'autocomplete': 'new-password',
        })
        self.fields['new_password2'].widget.attrs.update({
            'placeholder': 'Confirm new password',
            'autocomplete': 'new-password',
        })


class UserPasswordChangeForm(PasswordChangeForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['old_password'].widget.attrs.update({
            'placeholder': 'Current password',
            'autocomplete': 'current-password',
        })
        self.fields['new_password1'].widget.attrs.update({
            'placeholder': 'New password',
            'autocomplete': 'new-password',
        })
        self.fields['new_password2'].widget.attrs.update({
            'placeholder': 'Confirm new password',
            'autocomplete': 'new-password',
        })


class ProfileForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ('bio', 'email', 'profile_picture')
        widgets = {
            'bio': forms.Textarea(attrs={
                'placeholder': 'Tell us about yourself...',
                'rows': 4,
                'maxlength': BIO_MAX_LENGTH,
            }),
            'email': forms.EmailInput(attrs={
                'placeholder': 'you@example.com',
                'autocomplete': 'email',
            }),
            'profile_picture': forms.ClearableFileInput(attrs={'accept': IMAGE_ACCEPT}),
        }

    def clean_bio(self):
        bio = normalize_newlines(self.cleaned_data.get('bio') or '').strip()
        error = message_validation_error(bio, allow_empty=True)
        if error:
            raise forms.ValidationError(error)
        return bio

    def clean_email(self):
        email = (self.cleaned_data.get('email') or '').strip().lower()
        if email:
            taken = User.objects.filter(email__iexact=email)
            if self.instance and self.instance.pk:
                taken = taken.exclude(pk=self.instance.pk)
            if taken.exists():
                raise forms.ValidationError('An account with this email already exists.')
        return email

    def clean_profile_picture(self):
        picture = self.cleaned_data.get('profile_picture')
        if picture is False or not picture or isinstance(picture, FieldFile):
            return picture
        return normalize_image(picture, max_dimension=settings.AVATAR_MAX_DIMENSION)


class BaseMessageForm(forms.Form):
    text = forms.CharField(
        max_length=MESSAGE_MAX_LENGTH,
        strip=False,
        required=False,
        error_messages={'required': 'Message cannot be empty!'},
        widget=forms.Textarea(attrs={
            'placeholder': "What's on your mind?",
            'required': True,
            'maxlength': MESSAGE_MAX_LENGTH,
        }),
    )
    hidden_from = forms.ModelMultipleChoiceField(
        queryset=User.objects.none(),
        required=False,
        label='Hide from',
        widget=forms.SelectMultiple(attrs={'size': 5}),
    )
    hidden_from_usernames = forms.CharField(required=False, widget=forms.HiddenInput())
    images = MultipleImageField(label='Images')

    def __init__(self, *args, user=None, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)
        self.fields['hidden_from'].queryset = active_community_users(user)

    def clean(self):
        cleaned = super().clean()
        selected = list(cleaned.get('hidden_from') or [])
        raw = (cleaned.get('hidden_from_usernames') or self.data.get('hidden_from_usernames') or '').strip()
        if raw:
            names = [part.strip().lstrip('@') for part in raw.replace(',', ' ').split() if part.strip()]
            extra = list(active_community_users(self.user).filter(username__in=names))
            selected_ids = {user.pk for user in selected}
            for user in extra:
                if user.pk not in selected_ids:
                    selected.append(user)
                    selected_ids.add(user.pk)
        cleaned['hidden_from'] = selected
        return cleaned

    def clean_text(self):
        text = normalize_newlines(self.cleaned_data.get('text', '')).strip()
        error = message_validation_error(
            text,
            allow_empty=getattr(self, 'allow_empty_text', False),
            empty_label='Message',
        )
        if error:
            raise forms.ValidationError(error)
        return text


class MessageForm(BaseMessageForm):
    pass


class EditMessageForm(BaseMessageForm):
    def __init__(self, *args, existing_image_count=0, allow_empty_text=False, **kwargs):
        self.existing_image_count = existing_image_count
        self.allow_empty_text = allow_empty_text
        super().__init__(*args, **kwargs)
        self.fields['text'].widget.attrs.pop('placeholder', None)
        self.fields['text'].widget.attrs['rows'] = 8
        if allow_empty_text:
            self.fields['text'].required = False
            self.fields['text'].widget.attrs.pop('required', None)

    def clean(self):
        cleaned = super().clean()
        new_images = cleaned.get('images') or []
        max_images = settings.MAX_IMAGES_PER_POST
        if self.existing_image_count + len(new_images) > max_images:
            raise ValidationError(f'A post can have up to {max_images} images in total.')
        return cleaned


class BaseReplyForm(forms.Form):
    text = forms.CharField(
        max_length=REPLY_MAX_LENGTH,
        strip=False,
        required=False,
        error_messages={'required': 'Reply cannot be empty!'},
        widget=forms.Textarea(attrs={
            'rows': 2,
            'placeholder': 'Write a reply...',
            'maxlength': REPLY_MAX_LENGTH,
            'class': 'reply-input',
        }),
    )
    images = MultipleImageField(
        label='Images',
        max_images_setting='MAX_IMAGES_PER_REPLY',
    )
    parent_id = forms.IntegerField(required=False, widget=forms.HiddenInput())

    def clean_text(self):
        text = normalize_newlines(self.cleaned_data.get('text', '')).strip()
        error = message_validation_error(text, allow_empty=True, empty_label='Reply')
        if error:
            raise forms.ValidationError(error)
        return text

    def clean(self):
        cleaned = super().clean()
        text = cleaned.get('text') or ''
        images = cleaned.get('images') or []
        existing = getattr(self, 'existing_image_count', 0)
        if not text and not images and not existing and 'text' not in self.errors and 'images' not in self.errors:
            self.add_error('text', 'Reply cannot be empty!')
        return cleaned


class ReplyForm(BaseReplyForm):
    pass


class EditReplyForm(BaseReplyForm):
    def __init__(self, *args, existing_image_count=0, **kwargs):
        self.existing_image_count = existing_image_count
        super().__init__(*args, **kwargs)
        self.fields['text'].widget.attrs.pop('placeholder', None)
        self.fields['text'].widget.attrs['rows'] = 6
        self.fields.pop('parent_id', None)

    def clean(self):
        cleaned = super().clean()
        new_images = cleaned.get('images') or []
        max_images = settings.MAX_IMAGES_PER_REPLY
        if self.existing_image_count + len(new_images) > max_images:
            raise ValidationError(f'A reply can have up to {max_images} images in total.')
        return cleaned


class QuoteForm(BaseMessageForm):
    allow_empty_text = True

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['text'].required = False
        self.fields['text'].widget.attrs.pop('required', None)
        self.fields['text'].widget.attrs['placeholder'] = 'Add a comment (optional)'


class SharePostForm(forms.Form):
    receiver = forms.CharField()
    text = forms.CharField(
        required=False,
        max_length=PRIVATE_MESSAGE_MAX_LENGTH,
        widget=forms.Textarea(attrs={
            'rows': 2,
            'placeholder': 'Add a note (optional)',
            'maxlength': PRIVATE_MESSAGE_MAX_LENGTH,
        }),
    )

    def __init__(self, *args, user=None, post=None, **kwargs):
        self.user = user
        self.post = post
        super().__init__(*args, **kwargs)

    def clean_receiver(self):
        username = (self.cleaned_data.get('receiver') or '').strip()
        from .helpers import message_is_visible, resolve_message_receiver
        receiver, error, _status = resolve_message_receiver(self.user, username)
        if error == 'cannot send message to yourself':
            raise forms.ValidationError('You cannot send a message to yourself!')
        if error == 'cannot message this user':
            raise forms.ValidationError('You cannot message this user.')
        if error:
            raise forms.ValidationError('User not found.')
        if self.post is not None and not message_is_visible(receiver, self.post.pk):
            raise forms.ValidationError('That user cannot see this post.')
        return receiver

    def clean_text(self):
        return normalize_newlines(self.cleaned_data.get('text', '')).strip()


class NotificationPreferenceForm(forms.ModelForm):
    class Meta:
        model = User
        fields = (
            'notify_likes',
            'notify_replies',
            'notify_mentions',
            'notify_follows',
            'notify_quotes',
        )
        labels = {
            'notify_likes': 'Likes',
            'notify_replies': 'Replies',
            'notify_mentions': 'Mentions',
            'notify_follows': 'New followers',
            'notify_quotes': 'Quotes',
        }


class PrivateMessageForm(forms.Form):
    receiver = forms.CharField(widget=forms.HiddenInput())
    text = forms.CharField(
        required=False,
        max_length=PRIVATE_MESSAGE_MAX_LENGTH,
        widget=forms.Textarea(attrs={
            'rows': 1,
            'placeholder': 'Write a message...',
            'maxlength': PRIVATE_MESSAGE_MAX_LENGTH,
        }),
    )
    images = MultipleImageField(
        label='Images',
        max_images_setting='MAX_IMAGES_PER_PM',
    )

    def __init__(self, *args, user=None, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)

    def clean_receiver(self):
        username = (self.cleaned_data.get('receiver') or '').strip()
        from .helpers import resolve_message_receiver
        receiver, error, _status = resolve_message_receiver(self.user, username)
        if error == 'cannot send message to yourself':
            raise forms.ValidationError('You cannot send a message to yourself!')
        if error == 'cannot message this user':
            raise forms.ValidationError('You cannot message this user.')
        if error:
            raise forms.ValidationError('User not found.')
        return receiver

    def clean_text(self):
        return normalize_newlines(self.cleaned_data.get('text', '')).strip()

    def clean(self):
        cleaned = super().clean()
        text = cleaned.get('text') or ''
        images = cleaned.get('images') or []
        if not text and not images and 'text' not in self.errors and 'images' not in self.errors:
            self.add_error('text', 'Message cannot be empty.')
        return cleaned


class ReportForm(forms.Form):
    reason = forms.CharField(
        max_length=REPORT_REASON_MAX_LENGTH,
        strip=True,
        widget=forms.Textarea(attrs={
            'rows': 3,
            'maxlength': REPORT_REASON_MAX_LENGTH,
            'placeholder': 'Why are you reporting this?',
        }),
        error_messages={'required': 'Please describe why you are reporting this.'},
    )

    def clean_reason(self):
        reason = normalize_newlines(self.cleaned_data.get('reason') or '').strip()
        if not reason:
            raise forms.ValidationError('Please describe why you are reporting this.')
        return reason


class DeleteAccountForm(forms.Form):
    password = forms.CharField(
        widget=forms.PasswordInput(attrs={
            'placeholder': 'Current password',
            'autocomplete': 'current-password',
        }),
        error_messages={'required': 'Enter your current password to delete your account.'},
    )

    def __init__(self, user, *args, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)

    def clean_password(self):
        password = self.cleaned_data.get('password') or ''
        if not self.user.check_password(password):
            raise forms.ValidationError('That password is incorrect.')
        return password
