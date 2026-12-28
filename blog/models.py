from django.contrib.auth.models import AbstractUser
from django.db import models
from django.db.models.signals import post_delete
from django.dispatch import receiver


class User(AbstractUser):
    bio = models.TextField(blank=True, default='')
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

    def __str__(self):
        return self.username


class Message(models.Model):
    author = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='messages',
    )
    text = models.TextField()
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

    class Meta:
        ordering = ['-timestamp', '-id']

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


def _delete_file(field):
    if field:
        field.delete(save=False)


@receiver(post_delete, sender=User)
def delete_user_profile_picture(sender, instance, **kwargs):
    _delete_file(instance.profile_picture)


@receiver(post_delete, sender=MessageImage)
def delete_message_image_file(sender, instance, **kwargs):
    _delete_file(instance.image)


@receiver(post_delete, sender=PrivateMessageImage)
def delete_private_message_image_file(sender, instance, **kwargs):
    _delete_file(instance.image)
