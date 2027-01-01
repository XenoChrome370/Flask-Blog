from django.conf import settings

from .constants import MESSAGE_MAX_LENGTH, PRIVATE_MESSAGE_MAX_LENGTH, REPLY_MAX_LENGTH, REPORT_REASON_MAX_LENGTH
from .forms import ReportForm
from .helpers import unread_count_for, unread_notification_count_for


def blog_context(request):
    user = getattr(request, 'user', None)
    return {
        'unread_count': unread_count_for(user),
        'unread_notification_count': unread_notification_count_for(user),
        'message_max_length': MESSAGE_MAX_LENGTH,
        'reply_max_length': REPLY_MAX_LENGTH,
        'private_message_max_length': PRIVATE_MESSAGE_MAX_LENGTH,
        'max_images_per_post': settings.MAX_IMAGES_PER_POST,
        'max_images_per_pm': settings.MAX_IMAGES_PER_PM,
        'max_images_per_reply': settings.MAX_IMAGES_PER_REPLY,
        'max_image_size_mb': round(settings.MAX_IMAGE_FILE_SIZE / (1024 * 1024), 1),
        'report_reason_max_length': REPORT_REASON_MAX_LENGTH,
        'report_form': ReportForm() if user and getattr(user, 'is_authenticated', False) else None,
    }
