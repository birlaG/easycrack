import json
from unittest import mock
from django.contrib.auth.models import User
from django.core.files.base import ContentFile
from django.core.management import call_command
from django.test import TestCase, override_settings
import tempfile
from core import tasks
from core.models import Addition, Exam, Material, Paper, Question, Doubt
from core.services import ingest, insight, llm, search


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class FlowTests(TestCase):
    def setUp(self):
        call_command("seed_demo", stdout=open("/dev/null", "w"))
        self.exam = Exam.objects.get(slug="demo")
        self.q = Question.objects.get(paper__year=2024)
        User.objects.create_user("s", password="x-very-long-pass-1")

    def material(self, **fields):
        m = Material.objects.create(**fields)
        m.exams.add(self.exam)
        return m

    def login(self):
        self.client.login(username="s", password="x-very-long-pass-1")

    def test_answer_hidden_until_attempt(self):
        self.login()
        page = self.client.get(f"/q/{self.q.id}/").content.decode()
        self.assertNotIn("Answer: B. Why?", page)
        self.assertIn("not ready", self.client.get(f"/q/{self.q.id}/related/").content.decode())
        r = self.client.post(f"/q/{self.q.id}/answer/", {"chosen": "A"}).json()
        self.assertEqual((r["ok"], r["correct"]), (False, "B"))
        html = self.client.get(f"/q/{self.q.id}/related/").content.decode()
        self.assertIn("Answer: B. Why?", html)
        self.assertIn("Sample Paper 2 2025", html)  # cross-paper "asked in"
        self.assertIn("(was the answer)", html)
        self.assertIn("Demo Polity Notes, p.1", html)
        self.assertEqual(self.client.get("/revise/").status_code, 200)

    def test_unpublished_is_invisible(self):
        self.login()
        Question.objects.update(published=False)
        self.assertEqual(self.client.get(f"/q/{self.q.id}/").status_code, 404)

    def test_login_needed_and_public_pages(self):
        self.assertEqual(self.client.get(f"/q/{self.q.id}/").status_code, 302)
        for url in ("/", "/exam/demo/", "/plans/", "/login/", "/login/password/"):
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_hindi_search_keeps_vowel_signs(self):
        m = self.material(title="हिंदी", pasted_text="अनुच्छेद 17 अस्पृश्यता का अंत करता है।")
        ingest.index_material(m)
        self.assertEqual(search.find([self.exam], "अस्पृश्यता")[0].material, m)
        m.delete()
        self.assertEqual(search.find([self.exam], "अस्पृश्यता"), [])

    def test_answer_key_formats(self):
        self.assertEqual(ingest.parse_key("1-B, 2) d\n3: 4  4.(a)"), {1: "B", 2: "D", 3: "D", 4: "A"})

    def test_upload_pipeline_flags_key_conflict(self):
        extracted = {"questions": [{"number": 1, "text": "Which Article protects life?",
                                    "options": ["14", "21"], "topic": "Rights",
                                    "keywords": ["life"], "needs_figure": False}]}
        explained = {"answer": "B", "confidence": "high", "why_correct": "x", "options": [],
                     "title": "t", "sections": [{"heading": "h", "concept": "c", "blocks": [], "sources": [999999]}],
                     "traps": [], "quick_revision": [], "future_questions": [],
                     "tested_concepts": ["Article 21"]}
        p = Paper.objects.create(title="Up", year=2026, answer_key="1-A")
        p.exams.add(self.exam)
        p.file.save("p.txt", ContentFile(b"1. Which Article protects life?"))
        with mock.patch("core.services.llm.ask_json", side_effect=[extracted, explained]):
            tasks.process_paper(p.pk)
        q = p.questions.get()
        self.assertIn("disagrees", q.review_note)
        self.assertEqual(q.correct, "A")
        self.assertFalse(q.published)
        self.assertEqual(q.insight.status, "done")
        self.assertEqual(q.insight.data["sections"][0]["sources"], [])  # invented citation dropped

    def test_failure_is_recorded(self):
        p = Paper(title="Bad", year=2026)
        p.file.save("p.xyz", ContentFile(b"?"))
        tasks.process_paper(p.pk)
        p.refresh_from_db()
        self.assertEqual(p.status, "failed")
        self.assertIn("Unsupported", p.error)

    def doubt_result(self, **kw):
        base = {"relevant": True, "already_in_note": False, "where": "", "confidence": "high",
                "reply": "Because.", "title": "Penalty law",
                "blocks": [{"type": "para", "text": "<script>x</script> **key**", "items": [], "rows": []}]}
        return {**base, **kw}

    asked = 0

    def ask_doubt(self, result):
        self.asked += 1  # a new doubt each time; identical ones are reused
        with mock.patch("core.services.llm.ask_json", return_value=result):
            return self.client.post(f"/q/{self.q.id}/ask/", {"ask": f"why {self.asked}?"})

    def test_doubt_adds_to_the_note_for_everyone(self):
        self.login()
        self.client.post(f"/q/{self.q.id}/answer/", {"chosen": "B"})
        self.assertIn("Added", self.ask_doubt(self.doubt_result()).json()["message"])
        User.objects.create_user("t", password="x-very-long-pass-2")
        self.client.login(username="t", password="x-very-long-pass-2")
        self.client.post(f"/q/{self.q.id}/answer/", {"chosen": "A"})
        html = self.client.get(f"/q/{self.q.id}/related/").content.decode()
        self.assertIn("Penalty law", html)
        self.assertIn("&lt;script&gt;x&lt;/script&gt; <mark>key</mark>", html)
        self.assertNotIn("why 1?", html)  # another student's doubt stays private

    def test_doubt_not_added_when_present_or_offtopic_and_unsure_waits(self):
        self.login()
        self.client.post(f"/q/{self.q.id}/answer/", {"chosen": "B"})
        self.ask_doubt(self.doubt_result(already_in_note=True, where="Traps"))
        self.ask_doubt(self.doubt_result(relevant=False))
        self.assertEqual(Addition.objects.count(), 0)
        self.ask_doubt(self.doubt_result(confidence="medium"))
        self.assertEqual(Addition.objects.get().status, "pending")
        self.assertNotIn("Penalty law", self.client.get(f"/q/{self.q.id}/note/").content.decode())

    def test_doubts_are_limited(self):
        self.login()
        self.client.post(f"/q/{self.q.id}/answer/", {"chosen": "B"})
        with override_settings(DOUBTS_PER_DAY=1):
            self.assertEqual(self.ask_doubt(self.doubt_result()).status_code, 200)
            self.assertEqual(self.ask_doubt(self.doubt_result()).status_code, 429)
        self.assertEqual(Doubt.objects.count(), 1)

    def test_staff_can_read_before_publishing(self):
        User.objects.create_superuser("a2", "a@x.in", "x-very-long-pass-1")
        self.client.login(username="a2", password="x-very-long-pass-1")
        Question.objects.update(published=False)
        self.assertIn("Quick revision", self.client.get(f"/q/{self.q.id}/note/").content.decode())

    def test_new_material_appends_once_and_keeps_the_note(self):
        before = self.q.insight.data
        m = self.material(title="New", status="done",
                                    pasted_text="Article 17 untouchability: the penalty law is from 1955.")
        ingest.index_material(m)
        other = self.material(title="Unrelated", pasted_text="Rice needs water.")
        ingest.index_material(other)
        reply = {"has_new": True, "conflict": False, "title": "Penalty law",
                 "blocks": [{"type": "para", "text": "1955", "items": [], "rows": []}]}
        with mock.patch("core.services.llm.ask_json", return_value=reply) as ai:
            tasks.extend_note(self.q.pk, m.pk)
            tasks.extend_note(self.q.pk, m.pk)
            tasks.extend_note(self.q.pk, other.pk)
        self.assertEqual(ai.call_count, 1)  # no repeat, and no call for unrelated material
        self.q.insight.refresh_from_db()
        self.assertEqual(self.q.insight.data, before)
        self.assertEqual(self.q.additions.get().material, m)

    def test_same_doubt_is_answered_without_ai(self):
        self.login()
        self.client.post(f"/q/{self.q.id}/answer/", {"chosen": "B"})
        with mock.patch("core.services.llm.ask_json", return_value=self.doubt_result()) as ai:
            for text in ("Why 17?", "why 17"):
                r = self.client.post(f"/q/{self.q.id}/ask/", {"ask": text}).json()
                self.assertEqual(r["reply"], "Because.")
        self.assertEqual(ai.call_count, 1)

    def test_bihar_demo_paper(self):
        out = open("/dev/null", "w")
        call_command("load_bihar_adae", stdout=out)
        call_command("load_bihar_adae", stdout=out)  # safe to repeat
        qs = Question.objects.filter(paper__exams__slug="bihar-adae", published=True)
        self.assertEqual(qs.count(), 100)
        self.assertTrue(all(len(q.options) == 4 and q.correct in "ABCD" for q in qs))
        self.login()
        for n in (7, 8, 62, 82, 83):
            q = qs.get(number=n)
            r = self.client.post(f"/q/{q.id}/answer/", {"chosen": q.correct}).json()
            self.assertEqual(bool(r["doubt"]), n == 8)
            self.assertIn("Quick revision", self.client.get(f"/q/{q.id}/related/").content.decode())

    def test_pasting_official_key_later(self):
        call_command("load_bihar_adae", stdout=open("/dev/null", "w"))
        p = Paper.objects.get(exams__slug="bihar-adae")
        Paper.objects.filter(pk=p.pk).update(answer_key="82-A, 83-B")
        with mock.patch("core.services.llm.ask_json") as ai:
            tasks.process_paper(p.pk)
        ai.assert_not_called()
        same, changed = p.questions.get(number=82), p.questions.get(number=83)
        self.assertTrue(same.official and same.insight)
        self.assertEqual((changed.correct, changed.official), ("B", True))
        self.assertFalse(hasattr(changed, "insight"))

    def test_one_paper_in_many_exams(self):
        User.objects.create_superuser("boss", "b@x.in", "x-very-long-pass-1")
        self.client.login(username="boss", password="x-very-long-pass-1")
        data = {"name": "Second Exam", "slug": "second", "language": "Hindi", "active": "on",
                "copy_from": self.exam.pk, "price": 0, "free_questions": 5}
        with mock.patch("core.services.llm.ask_json") as ai:
            self.assertEqual(self.client.post("/admin/core/exam/add/", data).status_code, 302)
        ai.assert_not_called()  # sharing never rewrites notes
        second = Exam.objects.get(slug="second")
        self.assertEqual(second.papers.count(), 2)
        self.assertEqual(self.exam.papers.count(), 2)
        page = self.client.get("/exam/second/").content.decode()
        self.assertEqual(page.count("Sample Paper 1"), 1)
        self.assertIn("Second Exam</a>", self.client.get(f"/q/{self.q.id}/").content.decode())
        home = self.client.get("/").content.decode()
        self.assertEqual(home.count("2 papers · 2 questions"), 2)
        # remove from one exam, the other keeps it
        paper = self.q.paper
        self.client.post("/admin/core/paper/", {"action": f"remove_exam_{second.pk}", "_selected_action": [paper.pk]})
        self.assertEqual(list(paper.exams.all()), [self.exam])
        # deleting an exam keeps its papers and notes
        self.exam.delete()
        self.assertTrue(Question.objects.filter(pk=self.q.pk, insight__isnull=False).exists())
        second.papers.clear()
        self.assertEqual(self.client.get(f"/q/{self.q.id}/").status_code, 404)

    def test_material_of_another_exam_is_not_used(self):
        other = Exam.objects.create(name="Other", slug="other")
        m = self.material(title="Zed", pasted_text="zymology facts")
        ingest.index_material(m)
        self.assertEqual(search.find([other], "zymology"), [])
        m.all_exams = True
        m.save()
        self.assertEqual(search.find([other], "zymology")[0].material, m)

    def test_admin_pages(self):
        User.objects.create_superuser("a", "a@x.in", "x-very-long-pass-1")
        self.client.login(username="a", password="x-very-long-pass-1")
        for m in ("exam", "material", "paper", "question", "insight", "addition"):
            self.assertEqual(self.client.get(f"/admin/core/{m}/").status_code, 200, m)
        for url in (f"exam/{self.exam.pk}/change/", "exam/add/", "paper/add/", "material/add/"):
            self.assertEqual(self.client.get(f"/admin/core/{url}").status_code, 200, url)
        self.assertEqual(self.client.get(f"/admin/core/question/{self.q.id}/change/").status_code, 200)

    def test_free_model_answer_waits_for_approval(self):
        self.login()
        self.client.post(f"/q/{self.q.id}/answer/", {"chosen": "B"})
        answer = llm.Answer(self.doubt_result())
        answer.model = "gemini:free"
        self.ask_doubt(answer)
        extra = Addition.objects.get()
        self.assertEqual((extra.status, extra.model), ("pending", "gemini:free"))
        self.assertFalse(Doubt.objects.get().reusable)
