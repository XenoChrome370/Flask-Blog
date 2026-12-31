from django import template

from blog.helpers import format_post_text

register = template.Library()


@register.filter(name='post_text')
def post_text(value):
    return format_post_text(value)
