from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin

from .models import (
    Block,
    Hashtag,
    Message,
    MessageImage,
    PrivateMessage,
    PrivateMessageImage,
    Reply,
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
        ('Profile', {'fields': ('bio', 'profile_picture', 'banned')}),
    )
    add_fieldsets = DjangoUserAdmin.add_fieldsets + (
        ('Profile', {'fields': ('bio', 'profile_picture', 'banned')}),
    )
    autocomplete_fields = ('following', 'favorite_messages')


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
    autocomplete_fields = ('hidden_from', 'hashtags', 'mentions')
    readonly_fields = ('timestamp',)

    @admin.display(description='Text', ordering='text')
    def short_text(self, obj):
        return obj.text[:80]


@admin.register(Reply)
class ReplyAdmin(admin.ModelAdmin):
    list_display = ('id', 'message', 'author', 'short_text', 'created_at')
    search_fields = ('text', 'author__username')
    autocomplete_fields = ('message', 'author')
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
    autocomplete_fields = ('sender', 'receiver')
    readonly_fields = ('created_at',)

    @admin.display(description='Text')
    def short_text(self, obj):
        return obj.text[:80]
