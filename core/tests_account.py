from unittest import mock
from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from core.models import Exam, Order, Otp, Profile
from core.services import otp


@override_settings(DEBUG=True, MSG91_AUTH_KEY="", TEST_PAYMENTS=False, RAZORPAY_KEY_ID="")
class MobileLoginTests(TestCase):
    def send(self, mobile="9876543210"):
        return self.client.post("/login/", {"action": "send", "mobile": mobile})

    def verify(self, code, **extra):
        return self.client.post("/login/", {"action": "verify", "code": code, **extra})

    def test_first_login_creates_account_then_reuses_it(self):
        code = self.send("+91 98765-43210").context["shown"]
        self.assertRedirects(self.verify(code), "/profile/", fetch_redirect_response=False)
        user = Profile.objects.get(mobile="9876543210").user
        self.assertFalse(user.has_usable_password())
        self.client.post("/profile/", {"name": "Asha", "email": "a@x.in"})
        self.assertIn("Asha", self.client.get("/profile/").content.decode())
        self.client.logout()
        Otp.objects.all().delete()
        code = self.send().context["shown"]
        self.assertRedirects(self.verify(code, next="/revise/"), "/revise/", fetch_redirect_response=False)
        self.assertEqual(User.objects.count(), 1)

    def test_wrong_and_reused_codes_are_refused(self):
        code = self.send().context["shown"]
        wrong = "000000" if code != "000000" else "111111"
        for _ in range(5):
            self.assertIn("Wrong OTP", self.verify(wrong).content.decode())
        self.assertIn("expired", self.verify(code).content.decode())  # locked after 5 tries
        self.assertEqual(User.objects.count(), 0)

    def test_sending_is_limited(self):
        self.send()
        self.assertIn("Wait 30 seconds", self.send().content.decode())
        self.assertIn("10-digit", self.send("12345").content.decode())
        self.assertEqual(Otp.objects.count(), 1)

    def test_no_code_on_screen_on_a_live_server(self):
        with override_settings(DEBUG=False):
            page = self.send()
        self.assertIsNone(page.context["shown"])
        self.assertIn("not set up", page.content.decode())

    def test_sms_is_used_when_configured(self):
        with override_settings(MSG91_AUTH_KEY="k", MSG91_TEMPLATE_ID="t"), \
                mock.patch.object(otp, "_deliver") as deliver:
            page = self.send()
        self.assertIsNone(page.context["shown"])
        self.assertEqual(deliver.call_args.args[0], "9876543210")

    def test_outside_next_is_ignored_and_old_account_not_taken_over(self):
        old = User.objects.create_user("9876543210", password="x-very-long-pass-1")
        code = self.send().context["shown"]
        self.verify(code, next="https://evil.example/")
        self.assertNotEqual(Profile.objects.get().user, old)

    def test_test_payment_unlocks_without_money(self):
        exam = Exam.objects.create(name="E", slug="e", price=99)
        self.verify(self.send().context["shown"])
        self.assertIn("switched off", self.client.get("/plans/").content.decode())
        with override_settings(TEST_PAYMENTS=True):
            self.assertIn("test, no money", self.client.get("/plans/").content.decode())
            self.assertTrue(self.client.post("/exam/e/buy/").json()["test_paid"])
            self.assertIn("Unlocked", self.client.get("/plans/").content.decode())
        self.assertEqual(Order.objects.get().amount, 9900)
        self.assertIn(exam.name, self.client.get("/profile/").content.decode())

    def test_landing_for_visitors_and_desk_for_students(self):
        from django.core.management import call_command
        call_command("load_bihar_adae", stdout=open("/dev/null", "w"))
        page = self.client.get("/").content.decode()
        self.assertIn('id="try"', page)
        self.assertIn("Start free", page)
        self.verify(self.send().context["shown"])
        page = self.client.get("/").content.decode()
        self.assertIn("Start your first paper", page)
        self.assertNotIn('id="try"', page)
        q = Exam.objects.get(slug="bihar-adae").papers.get().questions.first()
        self.client.post(f"/q/{q.pk}/answer/", {"chosen": "A"})
        self.assertIn("Resume paper", self.client.get("/").content.decode())
        self.assertIn("accuracy", self.client.get("/profile/").content.decode())
