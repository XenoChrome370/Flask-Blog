import logging

from django.contrib.auth.models import AbstractUser
from django.db import models, transaction
from django.db.models import Q
from django.db.models.signals import post_delete, pre_save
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
    profile_picture = models.ImageField(upload_to='profiles/', blank=True, db_index=True)
    banned = models.BooleanField(default=False, db_index=True)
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
    pinned_message = models.ForeignKey(
        'Message',
        on_delete=models.SET_NULL,
        related_name='pinned_by',
        null=True,
        blank=True,
    )
    notify_likes = models.BooleanField(default=True)
    notify_replies = models.BooleanField(default=True)
    notify_mentions = models.BooleanField(default=True)
    notify_follows = models.BooleanField(default=True)
    notify_quotes = models.BooleanField(default=True)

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
    text = models.TextField(max_length=MESSAGE_MAX_LENGTH, blank=True, default='')
    timestamp = models.DateTimeField(auto_now_add=True)
    is_quote = models.BooleanField(default=False)
    quoted_message = models.ForeignKey(
        'self',
        on_delete=models.SET_NULL,
        related_name='quotes',
        null=True,
        blank=True,
    )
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
            models.CheckConstraint(
                condition=~Q(text='') | Q(is_quote=True),
                name='message_text_nonempty',
            ),
        ]

    def __str__(self):
        return f'{self.author.username}: {self.text[:40]}'


class MessageImage(models.Model):
    message = models.ForeignKey(
        Message,
        on_delete=models.CASCADE,
        related_name='images',
    )
    image = models.ImageField(upload_to='messages/', db_index=True)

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
    text = models.TextField(max_length=REPLY_MAX_LENGTH, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    parent = models.ForeignKey(
        'self',
        on_delete=models.SET_NULL,
        related_name='children',
        null=True,
        blank=True,
    )
    liked_by = models.ManyToManyField(
        User,
        related_name='liked_replies',
        blank=True,
    )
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

    def __str__(self):
        return f'{self.author.username}: {self.text[:40]}'


class ReplyImage(models.Model):
    reply = models.ForeignKey(
        Reply,
        on_delete=models.CASCADE,
        related_name='images',
    )
    image = models.ImageField(upload_to='replies/', db_index=True)

    class Meta:
        ordering = ['id']

    def __str__(self):
        return self.image.name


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
    shared_message = models.ForeignKey(
        Message,
        on_delete=models.SET_NULL,
        related_name='shared_in_private_messages',
        null=True,
        blank=True,
    )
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
    image = models.ImageField(upload_to='private_messages/', db_index=True)

    class Meta:
        ordering = ['id']

    def __str__(self):
        return self.image.name


class Notification(models.Model):
    KIND_MENTION = 'mention'
    KIND_REPLY = 'reply'
    KIND_LIKE = 'like'
    KIND_FOLLOW = 'follow'
    KIND_QUOTE = 'quote'
    KIND_REPLY_LIKE = 'reply_like'
    KIND_CHOICES = (
        (KIND_MENTION, 'Mention'),
        (KIND_REPLY, 'Reply'),
        (KIND_LIKE, 'Like'),
        (KIND_FOLLOW, 'Follow'),
        (KIND_QUOTE, 'Quote'),
        (KIND_REPLY_LIKE, 'Reply like'),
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


class Mute(models.Model):
    muter = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='mutes_made',
    )
    muted = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='mutes_received',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-id']
        constraints = [
            models.UniqueConstraint(fields=['muter', 'muted'], name='unique_mute_pair'),
            models.CheckConstraint(
                condition=~Q(muter=models.F('muted')),
                name='prevent_self_mute',
            ),
        ]

    def __str__(self):
        return f'{self.muter.username} muted {self.muted.username}'


class ConversationMute(models.Model):
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='conversation_mutes',
    )
    other = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='conversation_muted_by',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-id']
        constraints = [
            models.UniqueConstraint(fields=['user', 'other'], name='unique_conversation_mute'),
            models.CheckConstraint(
                condition=~Q(user=models.F('other')),
                name='prevent_self_conversation_mute',
            ),
        ]

    def __str__(self):
        return f'{self.user.username} muted chat with {self.other.username}'


class ConversationPin(models.Model):
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='conversation_pins',
    )
    other = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='conversation_pinned_by',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-id']
        constraints = [
            models.UniqueConstraint(fields=['user', 'other'], name='unique_conversation_pin'),
            models.CheckConstraint(
                condition=~Q(user=models.F('other')),
                name='prevent_self_conversation_pin',
            ),
        ]

    def __str__(self):
        return f'{self.user.username} pinned chat with {self.other.username}'


@receiver(pre_save, sender=User)
def delete_replaced_profile_picture(sender, instance, **kwargs):
    if not instance.pk:
        return
    try:
        previous = User.objects.get(pk=instance.pk)
    except User.DoesNotExist:
        return
    old_name = previous.profile_picture.name if previous.profile_picture else ''
    new_name = instance.profile_picture.name if instance.profile_picture else ''
    if old_name and old_name != new_name:
        schedule_file_deletion(previous.profile_picture.storage, old_name)


@receiver(post_delete, sender=User)
def delete_user_profile_picture(sender, instance, **kwargs):
    _schedule_field_file_delete(instance.profile_picture)


@receiver(post_delete, sender=MessageImage)
def delete_message_image_file(sender, instance, **kwargs):
    _schedule_field_file_delete(instance.image)


@receiver(post_delete, sender=ReplyImage)
def delete_reply_image_file(sender, instance, **kwargs):
    _schedule_field_file_delete(instance.image)


@receiver(post_delete, sender=PrivateMessageImage)
def delete_private_message_image_file(sender, instance, **kwargs):
    _schedule_field_file_delete(instance.image)
