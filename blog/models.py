import logging

from django.contrib.auth.models import AbstractUser
from django.db import models, transaction
from django.db.models import Q
from django.db.models.signals import post_delete
from django.dispatch import receiver

from .constants import (
    BIO_MAX_LENGTH,
    HASHTAG_MAX_LENGTH,
    MESSAGE_MAX_LENGTH,
    PRIVATE_MESSAGE_MAX_LENGTH,
    REPLY_MAX_LENGTH,
    REPORT_REASON_MAX_LENGTH,
)

logger = logging.getLogger(__name__)


def delete_stored_file(storage, name):
    try:
        storage.delete(name)
    except OSError:
        logger.exception('Failed to delete stored file %s', name)


def schedule_file_deletion(storage, name):
    if not storage or not name:
        return
    transaction.on_commit(lambda: delete_stored_file(storage, name))


def _schedule_field_file_delete(field):
    if field and field.name:
        schedule_file_deletion(field.storage, field.name)


class User(AbstractUser):
    bio = models.TextField(blank=True, default='', max_length=BIO_MAX_LENGTH)
    profile_picture = models.ImageField(upload_to='profiles/', blank=True)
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
        constraints = [
            models.UniqueConstraint(
                fields=['email'],
                condition=~Q(email=''),
                name='unique_nonempty_user_email',
            ),
        ]

    def __str__(self):
        return self.username


class Hashtag(models.Model):
    name = models.CharField(max_length=HASHTAG_MAX_LENGTH, unique=True)

    class Meta:
        ordering = ['name']
        constraints = [
            models.CheckConstraint(condition=~Q(name=''), name='hashtag_name_nonempty'),
        ]

    def __str__(self):
        return self.name


class Message(models.Model):
    author = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='messages',
    )
    text = models.TextField(max_length=MESSAGE_MAX_LENGTH)
    timestamp = models.DateTimeField(auto_now_add=True)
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
    hashtags = models.ManyToManyField(
        Hashtag,
        related_name='messages',
        blank=True,
    )
    mentions = models.ManyToManyField(
        User,
        related_name='mentioned_in_messages',
        blank=True,
    )

    class Meta:
        ordering = ['-timestamp', '-id']
        indexes = [
            models.Index(fields=['-timestamp', '-id'], name='message_feed_idx'),
        ]
        constraints = [
            models.CheckConstraint(condition=~Q(text=''), name='message_text_nonempty'),
        ]

    def __str__(self):
        return f'{self.author.username}: {self.text[:40]}'


class MessageImage(models.Model):
    message = models.ForeignKey(
        Message,
        on_delete=models.CASCADE,
        related_name='images',
    )
    image = models.ImageField(upload_to='messages/')

    class Meta:
        ordering = ['id']

    def __str__(self):
        return self.image.name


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
    text = models.TextField(max_length=REPLY_MAX_LENGTH)
    created_at = models.DateTimeField(auto_now_add=True)
    hashtags = models.ManyToManyField(
        Hashtag,
        related_name='replies',
        blank=True,
    )
    mentions = models.ManyToManyField(
        User,
        related_name='mentioned_in_replies',
        blank=True,
    )

    class Meta:
        ordering = ['id']
        verbose_name_plural = 'replies'
        constraints = [
            models.CheckConstraint(condition=~Q(text=''), name='reply_text_nonempty'),
        ]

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
    text = models.TextField(max_length=PRIVATE_MESSAGE_MAX_LENGTH, blank=True, default='')
    read = models.BooleanField(default=False)
    read_at = models.DateTimeField(null=True, blank=True)
    edited_at = models.DateTimeField(null=True, blank=True)
    deleted = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['id']
        indexes = [
            models.Index(fields=['receiver', 'read'], name='pm_receiver_read_idx'),
            models.Index(fields=['sender', 'receiver', 'id'], name='pm_sender_recv_idx'),
            models.Index(fields=['receiver', 'sender', 'id'], name='pm_recv_sender_idx'),
        ]

    def __str__(self):
        return f'{self.sender.username} -> {self.receiver.username}'


class PrivateMessageImage(models.Model):
    private_message = models.ForeignKey(
        PrivateMessage,
        on_delete=models.CASCADE,
        related_name='images',
    )
    image = models.ImageField(upload_to='private_messages/')

    class Meta:
        ordering = ['id']

    def __str__(self):
        return self.image.name


class Notification(models.Model):
    KIND_MENTION = 'mention'
    KIND_REPLY = 'reply'
    KIND_LIKE = 'like'
    KIND_FOLLOW = 'follow'
    KIND_CHOICES = (
        (KIND_MENTION, 'Mention'),
        (KIND_REPLY, 'Reply'),
        (KIND_LIKE, 'Like'),
        (KIND_FOLLOW, 'Follow'),
    )

    recipient = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='notifications',
    )
    actor = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='notifications_acted',
    )
    kind = models.CharField(max_length=16, choices=KIND_CHOICES)
    message = models.ForeignKey(
        Message,
        on_delete=models.CASCADE,
        related_name='notifications',
        null=True,
        blank=True,
    )
    reply = models.ForeignKey(
        Reply,
        on_delete=models.CASCADE,
        related_name='notifications',
        null=True,
        blank=True,
    )
    read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-id']
        indexes = [
            models.Index(fields=['recipient', 'read', '-created_at'], name='notif_recipient_read_idx'),
        ]

    def __str__(self):
        return f'{self.kind} for {self.recipient.username} from {self.actor.username}'


class Report(models.Model):
    TARGET_POST = 'post'
    TARGET_REPLY = 'reply'
    TARGET_USER = 'user'
    TARGET_CHOICES = (
        (TARGET_POST, 'Post'),
        (TARGET_REPLY, 'Reply'),
        (TARGET_USER, 'User'),
    )
    STATUS_OPEN = 'open'
    STATUS_RESOLVED = 'resolved'
    STATUS_DISMISSED = 'dismissed'
    STATUS_CHOICES = (
        (STATUS_OPEN, 'Open'),
        (STATUS_RESOLVED, 'Resolved'),
        (STATUS_DISMISSED, 'Dismissed'),
    )

    reporter = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='reports_filed',
    )
    target_type = models.CharField(max_length=16, choices=TARGET_CHOICES)
    reported_user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='reports_received',
    )
    message = models.ForeignKey(
        Message,
        on_delete=models.SET_NULL,
        related_name='reports',
        null=True,
        blank=True,
    )
    reply = models.ForeignKey(
        Reply,
        on_delete=models.SET_NULL,
        related_name='reports',
        null=True,
        blank=True,
    )
    reason = models.TextField(max_length=REPORT_REASON_MAX_LENGTH)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_OPEN)
    created_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        related_name='reports_reviewed',
        null=True,
        blank=True,
    )

    class Meta:
        ordering = ['-created_at', '-id']
        indexes = [
            models.Index(fields=['status', '-created_at'], name='report_status_created_idx'),
        ]
        constraints = [
            models.CheckConstraint(condition=~Q(reason=''), name='report_reason_nonempty'),
        ]

    def __str__(self):
        return f'{self.reporter.username} reported {self.target_type} ({self.status})'


class Block(models.Model):
    blocker = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='blocks_made',
    )
    blocked = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='blocks_received',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-id']
        constraints = [
            models.UniqueConstraint(fields=['blocker', 'blocked'], name='unique_block_pair'),
            models.CheckConstraint(
                condition=~Q(blocker=models.F('blocked')),
                name='prevent_self_block',
            ),
        ]

    def __str__(self):
        return f'{self.blocker.username} blocked {self.blocked.username}'


@receiver(post_delete, sender=User)
def delete_user_profile_picture(sender, instance, **kwargs):
    _schedule_field_file_delete(instance.profile_picture)


@receiver(post_delete, sender=MessageImage)
def delete_message_image_file(sender, instance, **kwargs):
    _schedule_field_file_delete(instance.image)


@receiver(post_delete, sender=PrivateMessageImage)
def delete_private_message_image_file(sender, instance, **kwargs):
    _schedule_field_file_delete(instance.image)
