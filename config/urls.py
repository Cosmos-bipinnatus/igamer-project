from django.contrib import admin
from django.urls import path
from games import views, analytics, admin_agent_views
urlpatterns = [
    path('admin/dashboard/', analytics.dashboard, name='analytics_dashboard'),
    path('admin/dashboard/export/feedback/', analytics.export_feedback_csv, name='analytics_export_feedback_csv'),
    path('admin/api/agent/chat/', admin_agent_views.agent_chat_api, name='admin_agent_chat'),
    path(
        'admin/api/agent/proposals/<int:proposal_id>/commit/',
        admin_agent_views.agent_proposal_commit_api,
        name='admin_agent_proposal_commit',
    ),
    path(
        'admin/api/agent/proposals/<int:proposal_id>/reject/',
        admin_agent_views.agent_proposal_reject_api,
        name='admin_agent_proposal_reject',
    ),
    path('api/events/', analytics.receive_event, name='receive_event'),
    path('api/feedback/', analytics.receive_feedback, name='receive_feedback'),
    path('admin/', analytics.admin_index_redirect, name='admin_root_redirect'),
    path('admin/', admin.site.urls),
    path('', views.home, name='home'),
    path('games/<int:pk>/', views.detail, name='detail'),
    path('games/<int:pk>/play/', views.play, name='play'),
    path('games/<int:pk>/frame/', views.game_frame, name='frame'),
    path('api/games/', views.api_games, name='api_games'),
    path('api/games/<int:pk>/access/', views.api_access, name='api_access'),
    path('api/auth/register/', views.api_register, name='api_register'),
    path('api/auth/login/', views.api_login, name='api_login'),
    path('api/auth/logout/', views.api_logout, name='api_logout'),
]
