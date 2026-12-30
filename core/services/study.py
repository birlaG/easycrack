"""Spaced revision and per-topic progress. No AI involved."""
from datetime import timedelta
from django.utils import timezone
from core.models import Attempt, Review

GAPS = [1, 3, 7, 15]  # days


def record(user_id, question, ok):
    """Call after every answer. A wrong one comes back; a right one on its due day moves it further."""
    today = timezone.localdate()
    if not ok:
        Review.objects.update_or_create(user_id=user_id, question=question,
                                        defaults={"step": 0, "due": today + timedelta(days=GAPS[0])})
        return
    row = Review.objects.filter(user_id=user_id, question=question).first()
    if not row or row.due > today:
        return
    if row.step + 1 >= len(GAPS):
        row.delete()
    else:
        row.step += 1
        row.due = today + timedelta(days=GAPS[row.step])
        row.save()


def latest_answers(user, question_ids):
    """{question id: was the latest answer right}"""
    rows = Attempt.objects.filter(user=user, question_id__in=question_ids).order_by("at")
    return dict(rows.values_list("question_id", "is_correct"))
