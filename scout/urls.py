from django.urls import path
from server import PUBLIC_ASSETS
from . import views

urlpatterns = [
    path("login", views.sign_in), path("logout", views.sign_out), path("join", views.join),
    path("admin", views.dashboard), path("history", views.history),
    path("api/admin", views.accounts), path("api/config", views.config),
    path("api/research", views.research_api), path("api/google-photos", views.photos),
    path("api/history/<int:batch_id>", views.download),
    path("", views.workspace),
    path("app.js", views.workspace, {"asset": "app.js"}),
    *[path(asset, views.workspace, {"asset": asset}) for asset in PUBLIC_ASSETS],
]
