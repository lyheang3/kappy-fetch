from django.urls import path, re_path
from . import views

urlpatterns = [
    path("login", views.sign_in), path("logout", views.sign_out), path("join", views.join),
    path("admin", views.dashboard), path("history", views.history),
    path("api/admin", views.accounts), path("api/config", views.config),
    path("api/research", views.research_api), path("api/google-photos", views.photos),
    path("api/history/<int:batch_id>", views.download),
    re_path(r"^(?P<asset>app.js|account.js|styles.css|favicon.svg)?$", views.workspace),
]
