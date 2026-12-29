from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.contrib.auth import views as auth
from django.urls import path
from core import views

admin.site.site_header = "EasyCrack — Admin"

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", views.home, name="home"),
    path("signup/", views.signup, name="signup"),
    path("login/", auth.LoginView.as_view(), name="login"),
    path("logout/", auth.LogoutView.as_view(), name="logout"),
    path("exam/<slug:slug>/", views.exam, name="exam"),
    path("paper/<int:paper_id>/", views.start, name="start"),
    path("q/<int:qid>/", views.question, name="question"),
    path("q/<int:qid>/answer/", views.answer, name="answer"),
    path("q/<int:qid>/related/", views.related, name="related"),
    path("q/<int:qid>/note/", views.note, name="note"),
    path("q/<int:qid>/ask/", views.ask, name="ask"),
    path("revise/", views.revise, name="revise"),
] + static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
