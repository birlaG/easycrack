"""Who may open what, and Razorpay. Without Razorpay keys the whole app is free.

A student gets `exam.free_questions` questions of each exam, then pays once for that exam.
"""
import base64
import hashlib
import hmac
import json
import urllib.request
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from core.models import FreeUse, Order


def has_keys():
    return bool(settings.RAZORPAY_KEY_ID and settings.RAZORPAY_KEY_SECRET)


def test_mode():
    return settings.TEST_PAYMENTS and not has_keys()


def payments_on():
    return has_keys() or test_mode()


def owns(user, exam):
    return Order.objects.filter(user=user, exam=exam, paid_at__isnull=False, revoked=False).exists()


def full_access(user, paper):
    """A paper is fully open if any exam it sits in is free or bought."""
    if not payments_on() or user.is_staff:
        return True
    exams = list(paper.exams.filter(active=True))
    return any(not e.price for e in exams) or Order.objects.filter(
        user=user, exam__in=exams, paid_at__isnull=False, revoked=False).exists()


def used(user, question):
    return FreeUse.objects.filter(user=user, question=question).exists()


def may_read(user, question):
    """The full note and doubts."""
    return full_access(user, question.paper) or used(user, question)


def free_left(user, exam):
    return max(exam.free_questions - FreeUse.objects.filter(user=user, exam=exam).count(), 0)


def may_see(user, question, exam):
    return may_read(user, question) or free_left(user, exam) > 0


def use(user, question, exam):
    """Called when a student answers. Returns False when the free questions are finished."""
    if may_read(user, question):
        return True
    with transaction.atomic():
        if not free_left(user, exam):
            return False
        FreeUse.objects.get_or_create(user=user, exam=exam, question=question)
    return True


def create_order(user, exam):
    amount = exam.price * 100
    auth = base64.b64encode(f"{settings.RAZORPAY_KEY_ID}:{settings.RAZORPAY_KEY_SECRET}".encode()).decode()
    req = urllib.request.Request(
        "https://api.razorpay.com/v1/orders",
        json.dumps({"amount": amount, "currency": "INR", "receipt": f"u{user.pk}-e{exam.pk}"}).encode(),
        {"Authorization": f"Basic {auth}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        rzp = json.load(r)
    return Order.objects.create(user=user, exam=exam, amount=amount, razorpay_order_id=rzp["id"])


def _signed(secret, message, signature):
    expected = hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()
    return bool(secret) and hmac.compare_digest(expected.encode(), (signature or "").encode())


def checkout_is_genuine(order_id, payment_id, signature):
    return _signed(settings.RAZORPAY_KEY_SECRET, f"{order_id}|{payment_id}".encode(), signature)


def webhook_is_genuine(body, signature):
    return _signed(settings.RAZORPAY_WEBHOOK_SECRET, body, signature)


def mark_paid(order_id, payment_id):
    """Safe to call twice (browser and webhook both report a payment)."""
    Order.objects.filter(razorpay_order_id=order_id, paid_at=None).update(
        paid_at=timezone.now(), payment_id=payment_id)
