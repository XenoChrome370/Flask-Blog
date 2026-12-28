from django import template
from django.utils.safestring import mark_safe

from blog.helpers import highlight_hashtags, nl2br_html

register = template.Library()


@register.filter(name='nl2br')
def nl2br(value):
    return mark_safe(nl2br_html(value))


@register.filter(name='hashtag_links')
def hashtag_links(value):
    if value is None:
        return ''
    return mark_safe(highlight_hashtags(str(value)))


@register.filter
def startswith(value, prefix):
    return str(value).startswith(str(prefix))


@register.filter
def liked_by_user(message, user):
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    return any(liker.pk == user.pk for liker in message.liked_by.all())


@register.filter
def favorited_by_user(message, user):
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    return any(favoriter.pk == user.pk for favoriter in message.favorited_by.all())
