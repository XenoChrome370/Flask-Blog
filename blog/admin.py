from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin
from django.utils import timezone

from .models import (
    Block,
    ConversationMute,
    ConversationPin,
    Hashtag,
    Message,
    MessageImage,
    Mute,
    Notification,
    PrivateMessage,
    PrivateMessageImage,
    Reply,
    ReplyImage,
    Report,
    User,
)


@admin.action(description='Ban selected users')
def ban_users(modeladmin, request, queryset):
    queryset.exclude(is_superuser=True).update(banned=True)


@admin.action(description='Unban selected users')
def unban_users(modeladmin, request, queryset):
    queryset.update(banned=False)


@admin.register(User)
class UserAdmin(DjangoUserAdmin):
    list_display = ('username', 'email', 'banned', 'is_staff', 'is_superuser')
    list_filter = ('banned', 'is_staff', 'is_superuser', 'is_active')
    search_fields = ('username', 'email', 'bio')
    actions = (ban_users, unban_users)
    fieldsets = DjangoUserAdmin.fieldsets + (
        ('Profile', {'fields': (
            'bio',
            'profile_picture',
            'banned',
            'pinned_message',
            'notify_likes',
            'notify_replies',
            'notify_mentions',
            'notify_follows',
            'notify_quotes',
        )}),
    )
    add_fieldsets = DjangoUserAdmin.add_fieldsets + (
        ('Profile', {'fields': ('bio', 'profile_picture', 'banned')}),
    )
    autocomplete_fields = ('following', 'favorite_messages', 'pinned_message')

    def save_model(self, request, obj, form, change):
        if obj.email:
            obj.email = obj.email.strip().lower()
        if obj.is_superuser:
            obj.banned = False
        super().save_model(request, obj, form, change)


@admin.register(Hashtag)
class HashtagAdmin(admin.ModelAdmin):
    list_display = ('id', 'name')
    search_fields = ('name',)


@admin.register(Block)
class BlockAdmin(admin.ModelAdmin):
    list_display = ('id', 'blocker', 'blocked', 'created_at')
    list_filter = ('created_at',)
    search_fields = ('blocker__username', 'blocked__username')
    autocomplete_fields = ('blocker', 'blocked')
    readonly_fields = ('created_at',)


@admin.register(Mute)
class MuteAdmin(admin.ModelAdmin):
    list_display = ('id', 'muter', 'muted', 'created_at')
    list_filter = ('created_at',)
    search_fields = ('muter__username', 'muted__username')
    autocomplete_fields = ('muter', 'muted')
    readonly_fields = ('created_at',)


@admin.register(ConversationMute)
class ConversationMuteAdmin(admin.ModelAdmin):
    list_display = ('id', 'user', 'other', 'created_at')
    search_fields = ('user__username', 'other__username')
    autocomplete_fields = ('user', 'other')
    readonly_fields = ('created_at',)


@admin.register(ConversationPin)
class ConversationPinAdmin(admin.ModelAdmin):
    list_display = ('id', 'user', 'other', 'created_at')
    search_fields = ('user__username', 'other__username')
    autocomplete_fields = ('user', 'other')
    readonly_fields = ('created_at',)


class MessageImageInline(admin.TabularInline):
    model = MessageImage
    extra = 0


class ReplyInline(admin.TabularInline):
    model = Reply
    extra = 0


@admin.register(Message)
class MessageAdmin(admin.ModelAdmin):
    list_display = ('id', 'author', 'short_text', 'timestamp')
    list_filter = ('timestamp',)
    search_fields = ('text', 'author__username')
    inlines = (MessageImageInline, ReplyInline)
    autocomplete_fields = ('hidden_from', 'hashtags', 'mentions', 'quoted_message')
    readonly_fields = ('timestamp',)

    @admin.display(description='Text', ordering='text')
    def short_text(self, obj):
        return obj.text[:80]


class ReplyImageInline(admin.TabularInline):
    model = ReplyImage
    extra = 0


@admin.register(Reply)
class ReplyAdmin(admin.ModelAdmin):
    list_display = ('id', 'message', 'author', 'parent', 'short_text', 'created_at')
    search_fields = ('text', 'author__username')
    inlines = (ReplyImageInline,)
    autocomplete_fields = ('message', 'author', 'parent', 'hashtags', 'mentions')
    readonly_fields = ('created_at',)

    @admin.display(description='Text')
    def short_text(self, obj):
        return obj.text[:80]


class PrivateMessageImageInline(admin.TabularInline):
    model = PrivateMessageImage
    extra = 0


@admin.register(PrivateMessage)
class PrivateMessageAdmin(admin.ModelAdmin):
    list_display = ('id', 'sender', 'receiver', 'short_text', 'read', 'created_at')
    list_filter = ('read', 'created_at')
    search_fields = ('text', 'sender__username', 'receiver__username')
    inlines = (PrivateMessageImageInline,)
    autocomplete_fields = ('sender', 'receiver', 'shared_message')
    readonly_fields = ('created_at',)

    @admin.display(description='Text')
    def short_text(self, obj):
        return obj.text[:80]


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ('id', 'recipient', 'actor', 'kind', 'read', 'created_at')
    list_filter = ('kind', 'read', 'created_at')
    search_fields = ('recipient__username', 'actor__username')
    autocomplete_fields = ('recipient', 'actor', 'message', 'reply')
    readonly_fields = ('created_at',)


@admin.action(description='Mark selected reports resolved')
def resolve_reports(modeladmin, request, queryset):
    queryset.update(status=Report.STATUS_RESOLVED, reviewed_at=timezone.now(), reviewed_by=request.user)


@admin.action(description='Dismiss selected reports')
def dismiss_reports(modeladmin, request, queryset):
    queryset.update(status=Report.STATUS_DISMISSED, reviewed_at=timezone.now(), reviewed_by=request.user)


@admin.action(description='Ban reported users')
def ban_reported_users(modeladmin, request, queryset):
    user_ids = queryset.values_list('reported_user_id', flat=True)
    User.objects.filter(pk__in=user_ids, is_superuser=False).update(banned=True)
    queryset.update(status=Report.STATUS_RESOLVED, reviewed_at=timezone.now(), reviewed_by=request.user)


@admin.register(Report)
class ReportAdmin(admin.ModelAdmin):
    list_display = ('id', 'reporter', 'target_type', 'reported_user', 'status', 'created_at')
    list_filter = ('status', 'target_type', 'created_at')
    search_fields = ('reason', 'reporter__username', 'reported_user__username')
    autocomplete_fields = ('reporter', 'reported_user', 'message', 'reply', 'reviewed_by')
    readonly_fields = ('created_at',)
    actions = (resolve_reports, dismiss_reports, ban_reported_users)
