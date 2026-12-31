from django.contrib.auth import views as auth_views
from django.urls import path

from . import views

urlpatterns = [
    path('', views.home, name='home'),
    path('signup/', views.signup, name='signup'),
    path('login/', views.login_view, name='login'),
    path('logout/', views.logout_view, name='logout'),
    path('password/change/', views.change_password, name='change_password'),
    path('password-reset/', views.ThrottledPasswordResetView.as_view(), name='password_reset'),
    path('password-reset/done/', auth_views.PasswordResetDoneView.as_view(), name='password_reset_done'),
    path('password-reset/<uidb64>/<token>/', views.ThrottledPasswordResetConfirmView.as_view(), name='password_reset_confirm'),
    path('password-reset/complete/', auth_views.PasswordResetCompleteView.as_view(), name='password_reset_complete'),
    path('about/', views.about, name='about'),
    path('users/', views.users_directory, name='users_directory'),
    path('users/<str:username>/follow/', views.follow_user, name='follow_user'),
    path('users/<str:username>/unfollow/', views.unfollow_user, name='unfollow_user'),
    path('users/<str:username>/block/', views.block_user, name='block_user'),
    path('users/<str:username>/unblock/', views.unblock_user, name='unblock_user'),
    path('users/<str:username>/', views.profile, name='profile'),
    path('profile/', views.my_profile, name='my_profile'),
    path('messages/new/', views.post_message, name='post'),
    path('messages/<int:pk>/', views.post_detail, name='post_detail'),
    path('messages/<int:pk>/like/', views.like_message, name='like_message'),
    path('messages/<int:pk>/favorite/', views.favorite_message, name='favorite_message'),
    path('messages/<int:pk>/unfavorite/', views.unfavorite_message, name='unfavorite_message'),
    path('messages/<int:pk>/reply/', views.reply, name='reply'),
    path('messages/<int:pk>/edit/', views.edit_message, name='edit_message'),
    path('messages/<int:pk>/delete/', views.delete_message, name='delete_message'),
    path('replies/<int:pk>/edit/', views.edit_reply, name='edit_reply'),
    path('replies/<int:pk>/delete/', views.delete_reply, name='delete_reply'),
    path('favorites/', views.favorites, name='favorites'),
    path('hashtags/<str:tag>/', views.view_hashtag, name='view_hashtag'),
    path('inbox/', views.private_messages_view, name='private_messages'),
    path('inbox/<str:username>/', views.conversation_view, name='conversation'),
    path('api/private-messages/', views.api_private_messages, name='api_private_messages'),
]
