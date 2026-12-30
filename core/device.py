"""One account, one device: the newest login wins and older ones are signed out."""
import secrets
from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.signals import user_logged_in
from django.dispatch import receiver
from django.http import JsonResponse
from django.shortcuts import redirect
from .models import Device


@receiver(user_logged_in)
def remember(sender, request, user, **kwargs):
    token = secrets.token_urlsafe(32)
    request.session["device"] = token
    Device.objects.update_or_create(user=user, defaults={"token": token})


class OneDevice:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = request.user
        # Staff are exempt so a teacher can work on a laptop and check on a phone.
        if user.is_authenticated and not user.is_staff:
            row = Device.objects.filter(user=user).first()
            if not row or row.token != request.session.get("device"):
                logout(request)
                text = "You were signed out because this account was used on another device."
                if request.method == "POST":
                    return JsonResponse({"error": text + " Log in again."}, status=401)
                messages.warning(request, text)
                return redirect("login")
        return self.get_response(request)
