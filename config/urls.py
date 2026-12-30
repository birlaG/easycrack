from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.contrib.auth import views as auth
from django.urls import path
from django.views.generic import RedirectView
from core import account, learn, pay, practice, pwa, views

admin.site.site_header = "EasyCrack — Admin"

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", views.home, name="home"),
    path("login/", account.mobile_login, name="login"),
    path("login/password/", auth.LoginView.as_view(), name="password_login"),
    path("signup/", RedirectView.as_view(url="/login/", query_string=True), name="signup"),
    path("profile/", account.profile, name="profile"),
    path("plans/", pay.plans, name="plans"),
    path("logout/", auth.LogoutView.as_view(), name="logout"),
    path("exam/<slug:slug>/", views.exam, name="exam"),
    path("paper/<int:paper_id>/", views.start, name="start"),
    path("q/<int:qid>/", views.question, name="question"),
    path("q/<int:qid>/answer/", views.answer, name="answer"),
    path("q/<int:qid>/related/", views.related, name="related"),
    path("q/<int:qid>/note/", views.note, name="note"),
    path("q/<int:qid>/ask/", views.ask, name="ask"),
    path("revise/", views.revise, name="revise"),
    path("q/<int:qid>/bookmark/", practice.bookmark, name="bookmark"),
    path("paper/<int:paper_id>/mock/", practice.mock_start, name="mock_start"),
    path("mock/<int:test_id>/", practice.mock, name="mock"),
    path("mock/<int:test_id>/save/", practice.mock_save, name="mock_save"),
    path("mock/<int:test_id>/submit/", practice.mock_submit, name="mock_submit"),
    path("exam/<slug:slug>/buy/", pay.buy, name="buy"),
    path("paid/", pay.paid, name="paid"),
    path("exam/<slug:slug>/syllabus/", learn.syllabus, name="syllabus"),
    path("exam/<slug:slug>/topic/<int:topic_id>/", learn.topic, name="topic"),
    path("razorpay/webhook/", pay.webhook, name="webhook"),
    path("sw.js", pwa.service_worker),
    path("manifest.webmanifest", pwa.manifest),
] + static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
