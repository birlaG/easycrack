from django.conf import settings
from .services import billing


def shop(request):
    return {"test_payments": billing.test_mode(), "paying": billing.payments_on()}
