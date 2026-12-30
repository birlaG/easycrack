"""Demo: Bihar ADAE Agricultural Engineering Paper II, 100 questions, visible to every student.

The booklet has no answer key. The answers were worked out by an AI assistant and are NOT official.
Five questions come with a full sample note; make the others in Admin > Questions > Regenerate.
"""
import json
from pathlib import Path
from django.core.management.base import BaseCommand
from django.db import transaction
from core.models import Exam, Paper, Question
from core.services import insight

DATA = Path(__file__).resolve().parents[2] / "demo"


class Command(BaseCommand):
    help = "Load the Bihar ADAE demo paper"

    @transaction.atomic
    def handle(self, *args, **kw):
        exam, _ = Exam.objects.get_or_create(slug="bihar-adae", defaults={
            "name": "Bihar ADAE (Agricultural Engineering)",
            "description": "Demo paper. Answers are not from an official key.", "price": 199})
        title = "Paper II, Series A (25/AGS/M-2023-06)"
        if Paper.objects.filter(title=title).exists():
            self.sample_topics(exam)
            return self.stdout.write("Already loaded.")
        paper = Paper.objects.create(title=title, year=2023, status="done")
        paper.exams.add(exam)
        notes = json.loads((DATA / "bihar_adae_notes.json").read_text(encoding="utf-8"))
        for row in json.loads((DATA / "bihar_adae.json").read_text(encoding="utf-8")):
            q = Question.objects.create(
                paper=paper, number=row["number"], text=row["text"], topic=row["topic"],
                options=[{"label": "ABCD"[i], "text": t} for i, t in enumerate(row["options"])],
                correct=row["answer"], official=False, published=True,
                review_note=f"Doubtful: {row['doubt']}" if row["doubt"] else "Answer chosen by AI. Please verify.")
            if str(q.number) in notes:
                keep = q.review_note
                insight.save(q, notes[str(q.number)], [])
                Question.objects.filter(pk=q.pk).update(review_note=keep, published=True)
        self.sample_topics(exam)
        self.stdout.write("Loaded 100 questions, 5 with full notes.")

    def sample_topics(self, exam):
        """A stand-in topic list taken from the paper, until the official syllabus is uploaded."""
        if exam.topics.exists():
            return
        topics = {}
        for q in Question.objects.filter(paper__exams=exam).order_by("number"):
            if q.topic:
                if q.topic not in topics:
                    topics[q.topic] = exam.topics.create(
                        subject="Sample list from the paper, not the official syllabus",
                        name=q.topic, order=len(topics))
                q.topics.add(topics[q.topic])
