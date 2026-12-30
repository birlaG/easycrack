"""One-time passwords by SMS (MSG91). Every SMS costs money, so sending is limited."""
import json
import logging
import re
import secrets
import urllib.parse
import urllib.request
from datetime import timedelta
from django.conf import settings
from django.db.models import F
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from core.models import Otp

LIFE = timedelta(minutes=5)
WAIT = timedelta(seconds=30)
PER_HOUR_MOBILE, PER_HOUR_IP, TRIES = 5, 30, 5


class OtpError(Exception):
    pass


def clean_mobile(text):
    """'+91 98765-43210' -> '9876543210'. Indian mobile numbers only."""
    digits = re.sub(r"[\s\-()]", "", text or "")
    digits = re.sub(r"^(\+91|91(?=\d{10}$)|0)", "", digits)
    if not re.fullmatch(r"[6-9]\d{9}", digits):
        raise OtpError("Enter a 10-digit mobile number.")
    return digits


def sms_ready():
    return bool(settings.MSG91_AUTH_KEY and settings.MSG91_TEMPLATE_ID)


def _hash(mobile, code):
    return salted_hmac("easycrack.otp", f"{mobile}:{code}", algorithm="sha256").hexdigest()


def _deliver(mobile, code):
    query = urllib.parse.urlencode({"template_id": settings.MSG91_TEMPLATE_ID, "mobile": "91" + mobile,
                                    "otp": code, "otp_expiry": 5})
    req = urllib.request.Request(f"https://control.msg91.com/api/v5/otp?{query}", b"{}",
                                 {"authkey": settings.MSG91_AUTH_KEY, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        reply = json.load(r)
    if reply.get("type") != "success":
        raise RuntimeError(str(reply)[:200])


def send(mobile, ip):
    """Returns the code only when it may be shown on screen (development without SMS)."""
    now = timezone.now()
    recent = Otp.objects.filter(created__gte=now - timedelta(hours=1))
    if recent.filter(mobile=mobile, created__gte=now - WAIT).exists():
        raise OtpError("OTP already sent. Wait 30 seconds before asking again.")
    if recent.filter(mobile=mobile).count() >= PER_HOUR_MOBILE or recent.filter(ip=ip).count() >= PER_HOUR_IP:
        raise OtpError("Too many OTP requests. Try again after an hour.")
    if not sms_ready() and not settings.DEBUG:
        raise OtpError("SMS login is not set up yet. Contact the admin.")
    code = f"{secrets.randbelow(10**6):06d}"
    row = Otp.objects.create(mobile=mobile, code_hash=_hash(mobile, code), ip=ip)
    if not sms_ready():
        return code
    try:
        _deliver(mobile, code)
    except Exception:
        logging.getLogger(__name__).exception("OTP SMS failed")
        row.delete()
        raise OtpError("Could not send the SMS. Try again.")
    return None


def verify(mobile, code):
    row = Otp.objects.filter(mobile=mobile, used=False, created__gte=timezone.now() - LIFE
                             ).order_by("-created", "-pk").first()
    # Count the try first, in the database, so parallel guesses cannot slip past the limit.
    if not row or not Otp.objects.filter(pk=row.pk, tries__lt=TRIES).update(tries=F("tries") + 1):
        raise OtpError("OTP expired. Ask for a new one.")
    if not constant_time_compare(row.code_hash, _hash(mobile, (code or "").strip())):
        raise OtpError("Wrong OTP.")
    if not Otp.objects.filter(pk=row.pk, used=False).update(used=True):
        raise OtpError("OTP expired. Ask for a new one.")
