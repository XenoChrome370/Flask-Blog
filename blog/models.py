from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    bio = models.TextField(blank=True, default='')
    profile_picture = models.CharField(max_length=255, blank=True, default='')
    banned = models.BooleanField(default=False)
    following = models.ManyToManyField(
        'self',
        symmetrical=False,
        related_name='follower_users',
        blank=True,
    )
    favorite_messages = models.ManyToManyField(
        'Message',
        related_name='favorited_by',
        blank=True,
    )

    class Meta:
        ordering = ['username']

    def __str__(self):
        return self.username

    def check_password(self, raw_password):
        if super().check_password(raw_password):
            return True
        from .passwords import check_legacy_password

        if self.password and check_legacy_password(self.password, raw_password):
            self.set_password(raw_password)
            self.save(update_fields=['password'])
            return True
        return False


class Message(models.Model):
    author = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='messages',
    )
    text = models.TextField()
    timestamp = models.DateTimeField(auto_now_add=True)
    image_filenames = models.JSONField(default=list, blank=True)
    liked_by = models.ManyToManyField(
        User,
        related_name='liked_messages',
        blank=True,
    )
    hidden_from = models.ManyToManyField(
        User,
        related_name='hidden_messages',
        blank=True,
    )

    class Meta:
        ordering = ['-timestamp', '-id']

    def __str__(self):
        return f'{self.author.username}: {self.text[:40]}'


class Reply(models.Model):
    message = models.ForeignKey(
        Message,
        on_delete=models.CASCADE,
        related_name='replies',
    )
    author = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='replies',
    )
    text = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['id']
        verbose_name_plural = 'replies'

    def __str__(self):
        return f'{self.author.username}: {self.text[:40]}'


class PrivateMessage(models.Model):
    sender = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='sent_private_messages',
    )
    receiver = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='received_private_messages',
    )
    text = models.TextField()
    images = models.JSONField(default=list, blank=True)
    read = models.BooleanField(default=False)
    hidden_from = models.ManyToManyField(
        User,
        related_name='hidden_private_messages',
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['id']

    def __str__(self):
        return f'{self.sender.username} -> {self.receiver.username}'
