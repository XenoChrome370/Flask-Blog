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
def lookup(mapping, key):
    if mapping is None:
        return None
    try:
        return mapping.get(key)
    except AttributeError:
        try:
            return mapping[key]
        except Exception:
            return None


@register.filter
def startswith(value, prefix):
    return str(value).startswith(str(prefix))
