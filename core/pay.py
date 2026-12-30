import json
import logging
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from .models import Exam, Order
from .services import billing


@login_required
@require_POST
def buy(request, slug):
    exam = get_object_or_404(Exam, slug=slug, active=True)
    if not billing.payments_on() or not exam.price:
        return JsonResponse({"error": "This exam is free."}, status=400)
    if billing.owns(request.user, exam):
        return JsonResponse({"error": "You already have this exam."}, status=400)
    try:
        order = billing.create_order(request.user, exam)
    except Exception:
        logging.getLogger(__name__).exception("Razorpay order failed")
        return JsonResponse({"error": "Could not start the payment. Try again."}, status=502)
    return JsonResponse({"key": settings.RAZORPAY_KEY_ID, "order_id": order.razorpay_order_id,
                         "amount": order.amount, "name": "EasyCrack", "description": exam.name})


@login_required
@require_POST
def paid(request):
    order = get_object_or_404(Order, user=request.user,
                              razorpay_order_id=request.POST.get("razorpay_order_id", ""))
    payment_id = request.POST.get("razorpay_payment_id", "")
    if not billing.checkout_is_genuine(order.razorpay_order_id, payment_id,
                                       request.POST.get("razorpay_signature", "")):
        return JsonResponse({"error": "Payment could not be verified."}, status=400)
    billing.mark_paid(order.razorpay_order_id, payment_id)
    return JsonResponse({"ok": True})


@csrf_exempt
@require_POST
def webhook(request):
    """Razorpay tells the server directly, in case the student's browser closed after paying."""
    if not billing.webhook_is_genuine(request.body, request.headers.get("X-Razorpay-Signature")):
        return HttpResponse(status=400)
    event = json.loads(request.body)
    if event.get("event") == "order.paid":
        payload = event["payload"]
        order_id = payload["order"]["entity"]["id"]
        if Order.objects.filter(razorpay_order_id=order_id).exists():
            billing.mark_paid(order_id, payload["payment"]["entity"]["id"])
    return HttpResponse(status=200)
