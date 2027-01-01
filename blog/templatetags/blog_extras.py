from django import template
from django.utils.safestring import mark_safe

from blog.helpers import format_post_text

register = template.Library()


@register.filter(name='post_text')
def post_text(value):
    return format_post_text(value)


@register.simple_tag
def described_widget(field):
    attrs = {}
    if field.errors:
        attrs['aria-invalid'] = 'true'
        attrs['aria-describedby'] = f'{field.auto_id}-errors'
    return mark_safe(field.as_widget(attrs=attrs))
