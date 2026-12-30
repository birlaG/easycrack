import hashlib
import hmac
import json
from datetime import timedelta
from unittest import mock
from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.utils import timezone
from core import tasks
from core.models import Attempt, Bookmark, Exam, FreeUse, MockTest, Order, Paper, Review

PASSWORD = "x-very-long-pass-1"


@override_settings(TEST_PAYMENTS=False, RAZORPAY_KEY_ID="rzp_test_x", RAZORPAY_KEY_SECRET="s3", RAZORPAY_WEBHOOK_SECRET="hook")
class ShopTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("load_bihar_adae", stdout=open("/dev/null", "w"))
        Exam.objects.filter(slug="bihar-adae").update(price=199)
        cls.exam = Exam.objects.get(slug="bihar-adae")
        cls.paper = Paper.objects.get()
        cls.qs = list(cls.paper.questions.all())
        cls.user = User.objects.create_user("s", password=PASSWORD)

    def setUp(self):
        self.client.login(username="s", password=PASSWORD)

    def answer(self, q):
        return self.client.post(f"/q/{q.pk}/answer/", {"chosen": "A"})

    def order(self):
        return Order.objects.create(user=self.user, exam=self.exam, amount=19900, razorpay_order_id="order_1")

    def sign(self, secret, message):
        return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()

    def test_five_free_questions_then_locked(self):
        for q in self.qs[:5]:
            self.assertEqual(self.answer(q).status_code, 200)
        self.assertEqual(self.answer(self.qs[5]).status_code, 402)
        self.assertIn("Unlock", self.client.get(f"/q/{self.qs[5].pk}/").content.decode())
        self.assertNotIn(self.qs[5].text[:30], self.client.get(f"/q/{self.qs[5].pk}/note/").content.decode())
        # solved ones stay open
        self.assertEqual(self.answer(self.qs[0]).status_code, 200)
        self.assertIn(self.qs[0].text[:20], self.client.get(f"/q/{self.qs[0].pk}/note/").content.decode())
        self.assertNotIn("Unlock", self.client.get(f"/q/{self.qs[0].pk}/").content.decode())
        self.assertEqual(FreeUse.objects.count(), 5)
        # mock tests would open the whole paper, so they need the exam
        self.client.post(f"/paper/{self.paper.pk}/mock/", {"minutes": 10})
        self.assertEqual(MockTest.objects.count(), 0)

    def test_payment_unlocks_only_with_a_true_signature(self):
        self.order()
        data = {"razorpay_order_id": "order_1", "razorpay_payment_id": "pay_1", "razorpay_signature": "bad"}
        self.assertEqual(self.client.post("/paid/", data).status_code, 400)
        data["razorpay_signature"] = self.sign("s3", b"order_1|pay_1")
        self.assertEqual(self.client.post("/paid/", data).status_code, 200)
        for q in self.qs[:8]:
            self.assertEqual(self.answer(q).status_code, 200)
        self.assertEqual(self.client.post(f"/exam/bihar-adae/buy/").status_code, 400)  # no paying twice
        Order.objects.update(revoked=True)
        self.assertEqual(self.answer(self.qs[9]).status_code, 200)  # free ones still unused
        self.assertEqual(FreeUse.objects.count(), 1)

    def test_webhook_marks_paid_once(self):
        self.order()
        body = json.dumps({"event": "order.paid", "payload": {
            "order": {"entity": {"id": "order_1"}}, "payment": {"entity": {"id": "pay_9"}}}}).encode()
        outsider = Client()
        post = lambda sig: outsider.post("/razorpay/webhook/", body, content_type="application/json",
                                         HTTP_X_RAZORPAY_SIGNATURE=sig).status_code
        self.assertEqual(post("nope"), 400)
        self.assertIsNone(Order.objects.get().paid_at)
        self.assertEqual(post(self.sign("hook", body)), 200)
        first = Order.objects.get().paid_at
        post(self.sign("hook", body))
        self.assertEqual(Order.objects.get().paid_at, first)

    def test_buy_uses_the_exam_price(self):
        reply = mock.MagicMock()
        reply.__enter__.return_value.read.return_value = b'{"id": "order_7"}'
        with mock.patch("urllib.request.urlopen", return_value=reply):
            r = self.client.post("/exam/bihar-adae/buy/", {"amount": 1}).json()
        self.assertEqual((r["amount"], r["order_id"]), (19900, "order_7"))

    def test_second_login_signs_out_the_first(self):
        other = Client()
        other.login(username="s", password=PASSWORD)
        self.assertEqual(other.get("/revise/").status_code, 200)
        r = self.client.get("/revise/")
        self.assertRedirects(r, "/login/", fetch_redirect_response=False)
        self.assertIn("another device", self.client.get("/login/").content.decode())
        self.assertEqual(other.get("/revise/").status_code, 200)

    def test_staff_may_use_two_devices(self):
        User.objects.create_superuser("boss", "b@x.in", PASSWORD)
        a, b = Client(), Client()
        for c in (a, b):
            c.login(username="boss", password=PASSWORD)
        self.assertEqual(a.get("/admin/").status_code, 200)

    def test_mock_test_saves_scores_and_hides_answers(self):
        self.order()
        Order.objects.update(paid_at=timezone.now())
        self.client.post(f"/paper/{self.paper.pk}/mock/", {"minutes": 10, "negative": "0.25"})
        test = MockTest.objects.get()
        page = self.client.get(f"/mock/{test.pk}/").content.decode()
        self.assertNotIn("Correct:", page)
        right, wrong = self.qs[0], self.qs[1]
        bad = next(x for x in "ABCD" if x != wrong.correct)
        for q, choice in ((right, right.correct), (wrong, bad)):
            self.client.post(f"/mock/{test.pk}/save/", {"q": q.pk, "choice": choice})
        self.assertEqual(self.client.post(f"/mock/{test.pk}/save/", {"q": right.pk, "choice": "Z"}).status_code, 400)
        self.client.post(f"/mock/{test.pk}/submit/")
        self.client.post(f"/mock/{test.pk}/submit/")
        test.refresh_from_db()
        self.assertEqual((test.correct, test.wrong, test.score, Attempt.objects.count()), (1, 1, 0.75, 2))
        self.assertIn("skipped", self.client.get(f"/mock/{test.pk}/").content.decode())

    def test_late_mock_answers_are_refused(self):
        self.order()
        Order.objects.update(paid_at=timezone.now())
        self.client.post(f"/paper/{self.paper.pk}/mock/", {"minutes": 1})
        MockTest.objects.update(started=timezone.now() - timedelta(minutes=5))
        test = MockTest.objects.get()
        self.assertEqual(self.client.post(f"/mock/{test.pk}/save/", {"q": self.qs[0].pk, "choice": "A"}).status_code, 400)
        self.assertIn("Result", self.client.get(f"/mock/{test.pk}/").content.decode())

    def test_bookmark_and_install_files(self):
        url = f"/q/{self.qs[0].pk}/bookmark/"
        self.assertTrue(self.client.post(url).json()["saved"])
        self.assertIn("★", self.client.get("/revise/").content.decode())
        self.assertFalse(self.client.post(url).json()["saved"])
        self.assertEqual(Bookmark.objects.count(), 0)
        self.assertEqual(self.client.get("/sw.js").status_code, 200)
        self.assertEqual(self.client.get("/manifest.webmanifest").json()["short_name"], "EasyCrack")

    def test_free_without_keys(self):
        with override_settings(RAZORPAY_KEY_ID="", TEST_PAYMENTS=False):
            for q in self.qs[:7]:
                self.assertEqual(self.answer(q).status_code, 200)

    def test_syllabus_weightage_and_topic_practice(self):
        page = self.client.get("/exam/bihar-adae/syllabus/").content.decode()
        self.assertIn("Farm machinery", page)
        self.assertIn("Unlock this exam", page)  # tracker is paid
        t = self.exam.topics.get(name="Thermodynamics and energy")
        listing = self.client.get(f"/exam/bihar-adae/topic/{t.pk}/").content.decode()
        self.assertNotIn(self.qs[0].text[:30], listing)  # locked text stays hidden
        self.order()
        Order.objects.update(paid_at=timezone.now())
        self.assertIn(self.qs[0].text[:30], self.client.get(f"/exam/bihar-adae/topic/{t.pk}/").content.decode())
        self.answer(self.qs[0])
        self.assertIn("1 solved", self.client.get("/exam/bihar-adae/syllabus/").content.decode())

    def test_wrong_answers_come_back_at_growing_gaps(self):
        self.order()
        Order.objects.update(paid_at=timezone.now())
        q = self.qs[0]
        wrong = next(x for x in "ABCD" if x != q.correct)
        self.client.post(f"/q/{q.pk}/answer/", {"chosen": wrong})
        row = Review.objects.get()
        self.assertEqual((row.step, row.due), (0, timezone.localdate() + timedelta(days=1)))
        self.client.post(f"/q/{q.pk}/answer/", {"chosen": q.correct})  # early: no change
        self.assertEqual(Review.objects.get().step, 0)
        for step in (1, 2, 3):
            Review.objects.update(due=timezone.localdate())
            self.assertIn(q.text[:30], self.client.get("/revise/").content.decode())
            self.client.post(f"/q/{q.pk}/answer/", {"chosen": q.correct})
            self.assertEqual(Review.objects.get().step, step)
        Review.objects.update(due=timezone.localdate())
        self.client.post(f"/q/{q.pk}/answer/", {"chosen": q.correct})
        self.assertFalse(Review.objects.exists())

    def test_admin_syllabus_makes_topics_and_tags(self):
        exam = Exam.objects.create(name="New", slug="new", syllabus_text="Unit 1: Heat, Power")
        self.paper.exams.add(exam)

        def reply(system, content, schema, **kw):
            if "topics" in schema["properties"]:
                return {"topics": [{"subject": "Unit 1", "name": "Heat"}]}
            topic = exam.topics.get().pk
            return {"items": [{"question": q.pk, "topics": [topic, 999999]} for q in self.qs]}

        with mock.patch("core.services.llm.ask_json", side_effect=reply):
            tasks.process_syllabus(exam.pk)
            tasks.process_syllabus(exam.pk)  # again: nothing is doubled
        exam.refresh_from_db()
        self.assertEqual((exam.syllabus_status, exam.topics.count()), ("done", 1))
        self.assertEqual(exam.topics.get().questions.count(), 100)
        User.objects.create_superuser("boss", "b@x.in", PASSWORD)
        self.client.login(username="boss", password=PASSWORD)
        for url in ("/admin/core/topic/", "/admin/core/exam/", f"/admin/core/exam/{exam.pk}/change/",
                    f"/admin/core/question/{self.qs[0].pk}/change/"):
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_protected_page_leads_to_login_and_back(self):
        visitor = Client()
        url = f"/paper/{self.paper.pk}/"
        r = visitor.get(url, follow=True)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.redirect_chain[0][0], f"/login/?next={url}")
        r = visitor.post("/login/password/?next=" + url, {"username": "s", "password": PASSWORD, "next": url})
        self.assertEqual(r.headers["Location"], url)
