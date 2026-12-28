from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin

from .models import Message, MessageImage, PrivateMessage, PrivateMessageImage, Reply, User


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
        ('Profile', {'fields': ('bio', 'profile_picture', 'banned', 'following', 'favorite_messages')}),
    )
    add_fieldsets = DjangoUserAdmin.add_fieldsets + (
        ('Profile', {'fields': ('bio', 'profile_picture', 'banned')}),
    )
    filter_horizontal = DjangoUserAdmin.filter_horizontal + ('following', 'favorite_messages')


class MessageImageInline(admin.TabularInline):
    model = MessageImage
    extra = 0


class ReplyInline(admin.TabularInline):
    model = Reply
    extra = 0


@admin.register(Message)
class MessageAdmin(admin.ModelAdmin):
    list_display = ('id', 'author', 'text', 'timestamp')
    list_filter = ('timestamp',)
    search_fields = ('text', 'author__username')
    inlines = (MessageImageInline, ReplyInline)
    filter_horizontal = ('liked_by', 'hidden_from')


@admin.register(Reply)
class ReplyAdmin(admin.ModelAdmin):
    list_display = ('id', 'message', 'author', 'text', 'created_at')
    search_fields = ('text', 'author__username')


class PrivateMessageImageInline(admin.TabularInline):
    model = PrivateMessageImage
    extra = 0


@admin.register(PrivateMessage)
class PrivateMessageAdmin(admin.ModelAdmin):
    list_display = ('id', 'sender', 'receiver', 'text', 'read', 'created_at')
    list_filter = ('read', 'created_at')
    search_fields = ('text', 'sender__username', 'receiver__username')
    inlines = (PrivateMessageImageInline,)
    filter_horizontal = ('hidden_from',)
