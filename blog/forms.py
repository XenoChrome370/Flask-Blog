from django import forms
from django.contrib.auth.forms import AuthenticationForm, PasswordChangeForm, UserCreationForm

from .helpers import allowed_file, message_validation_error, normalize_newlines
from .models import User


class SignUpForm(UserCreationForm):
    class Meta:
        model = User
        fields = ('username',)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['username'].widget.attrs.update({
            'placeholder': 'Choose a username',
            'autocomplete': 'username',
            'autofocus': True,
        })
        self.fields['password1'].widget.attrs.update({
            'placeholder': 'Create a password',
            'autocomplete': 'new-password',
        })
        self.fields['password2'].widget.attrs.update({
            'placeholder': 'Repeat your password',
            'autocomplete': 'new-password',
        })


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


class MessageForm(forms.Form):
    text = forms.CharField(
        widget=forms.Textarea(attrs={
            'placeholder': "What's on your mind?",
            'required': True,
        }),
    )
    hidden_from = forms.ModelMultipleChoiceField(
        queryset=User.objects.none(),
        required=False,
        widget=forms.SelectMultiple(attrs={'size': 4}),
    )

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        queryset = User.objects.all()
        if user is not None:
            queryset = queryset.exclude(pk=user.pk)
        self.fields['hidden_from'].queryset = queryset

    def clean_text(self):
        text = normalize_newlines(self.cleaned_data.get('text', ''))
        error = message_validation_error(text)
        if error:
            raise forms.ValidationError(error)
        return text


class ReplyForm(forms.Form):
    text = forms.CharField(
        widget=forms.TextInput(attrs={
            'placeholder': 'Write a reply...',
            'required': True,
        }),
    )

    def clean_text(self):
        text = normalize_newlines(self.cleaned_data.get('text', '')).strip()
        error = message_validation_error(text)
        if error:
            raise forms.ValidationError(error)
        return text


class EditMessageForm(forms.Form):
    text = forms.CharField(widget=forms.Textarea(attrs={'required': True}))

    def clean_text(self):
        text = normalize_newlines(self.cleaned_data.get('text', ''))
        if not text.strip():
            raise forms.ValidationError('Message cannot be empty!')
        return text


class EditReplyForm(forms.Form):
    text = forms.CharField(widget=forms.Textarea(attrs={'required': True}))

    def clean_text(self):
        text = normalize_newlines(self.cleaned_data.get('text', '')).strip()
        if not text:
            raise forms.ValidationError('Reply cannot be empty!')
        return text


class ProfileForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ('bio', 'profile_picture')
        widgets = {
            'bio': forms.Textarea(attrs={
                'placeholder': 'Tell us about yourself...',
                'rows': 4,
            }),
        }

    def clean_bio(self):
        bio = (self.cleaned_data.get('bio') or '').strip()
        if bio:
            error = message_validation_error(bio)
            if error:
                raise forms.ValidationError(error)
        return bio

    def clean_profile_picture(self):
        picture = self.cleaned_data.get('profile_picture')
        if picture and hasattr(picture, 'name') and not allowed_file(picture.name):
            raise forms.ValidationError(
                'Invalid file type. Only PNG, JPG, JPEG, and GIF files are allowed.'
            )
        return picture


class PrivateMessageForm(forms.Form):
    receiver = forms.CharField(widget=forms.HiddenInput())
    text = forms.CharField(
        widget=forms.Textarea(attrs={
            'rows': 4,
            'placeholder': 'Write your message...',
            'required': True,
        }),
    )

    def __init__(self, *args, user=None, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)

    def clean_receiver(self):
        username = (self.cleaned_data.get('receiver') or '').strip()
        if not username:
            raise forms.ValidationError('User not found!')
        if self.user and username == self.user.username:
            raise forms.ValidationError('You cannot send a message to yourself!')
        receiver = User.objects.filter(username=username).first()
        if receiver is None:
            raise forms.ValidationError('User not found!')
        return receiver

    def clean_text(self):
        return normalize_newlines(self.cleaned_data.get('text', '')).strip()


def validate_uploaded_images(files):
    filenames_ok = True
    for uploaded in files:
        if not uploaded or not uploaded.name:
            continue
        if not allowed_file(uploaded.name):
            return False
    return filenames_ok
