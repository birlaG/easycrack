"""Mobile + OTP login (which also signs up new students) and the profile page."""
import secrets
from django import forms
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.db import IntegrityError, transaction
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from .models import Attempt, Device, MockTest, Order, Profile
from .services import otp


def _next(request):
    url = request.POST.get("next") or request.GET.get("next") or ""
    ok = url_has_allowed_host_and_scheme(url, {request.get_host()}, require_https=request.is_secure())
    return url if ok else ""


def _ip(request):
    # Nginx sets X-Real-IP; without it REMOTE_ADDR is the visitor.
    return (request.headers.get("X-Real-IP") or request.META.get("REMOTE_ADDR", ""))[:45]


def _student(mobile):
    """The account of this mobile number, made on first login."""
    row = Profile.objects.filter(mobile=mobile).select_related("user").first()
    if row:
        return row.user, False
    try:
        with transaction.atomic():
            # Never take over an existing account that merely has the number as its username.
            username = mobile if not User.objects.filter(username=mobile).exists() else \
                f"{mobile}-{secrets.token_hex(3)}"
            user = User.objects.create_user(username)  # no password: OTP only
            Profile.objects.create(user=user, mobile=mobile)
        return user, True
    except IntegrityError:
        return Profile.objects.get(mobile=mobile).user, False


def mobile_login(request):
    mobile, error, shown = request.session.get("otp_mobile", ""), "", None
    step = "number"
    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "change":
                request.session.pop("otp_mobile", None)
                mobile = ""
            elif action == "send":
                mobile = otp.clean_mobile(request.POST.get("mobile") or mobile)
                shown = otp.send(mobile, _ip(request))
                request.session["otp_mobile"] = mobile
                step = "code"
            elif action == "verify" and mobile:
                step = "code"
                otp.verify(mobile, request.POST.get("code"))
                user, new = _student(mobile)
                if not user.is_active:
                    raise otp.OtpError("This account is blocked.")
                target = _next(request)
                request.session.pop("otp_mobile", None)
                login(request, user, backend="django.contrib.auth.backends.ModelBackend")
                if new:
                    messages.success(request, "Welcome! Add your name to finish your profile.")
                    return redirect("profile")
                return redirect(target or "home")
        except otp.OtpError as e:
            error = str(e)
    return render(request, "registration/mobile_login.html", {
        "step": step, "mobile": mobile, "error": error, "shown": shown, "next": _next(request)})


class ProfileForm(forms.ModelForm):
    class Meta:
        model = Profile
        fields = ["name", "email", "target_exam"]
        labels = {"name": "Your name", "target_exam": "Preparing for"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["target_exam"].empty_label = "Choose an exam"
        self.fields["target_exam"].queryset = self.fields["target_exam"].queryset.filter(active=True)


@login_required
def profile(request):
    row = Profile.objects.filter(user=request.user).first()
    form = ProfileForm(request.POST or None, instance=row) if row else None
    if form and form.is_valid():
        form.save()
        messages.success(request, "Profile saved.")
        return redirect("profile")
    latest = dict(Attempt.objects.filter(user=request.user).order_by("at").values_list("question_id", "is_correct"))
    return render(request, "core/profile.html", {
        "row": row, "form": form,
        "initial": ((row.name if row else request.user.username) or "S")[:1].upper(),
        "accuracy": round(100 * sum(latest.values()) / len(latest)) if latest else 0,
        "mocks": MockTest.objects.filter(user=request.user, finished__isnull=False).count(),
        "orders": Order.objects.filter(user=request.user, paid_at__isnull=False, revoked=False).select_related("exam"),
        "solved": len(latest),
        "device": Device.objects.filter(user=request.user).first()})
