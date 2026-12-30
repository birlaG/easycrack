"""Timed mock tests and bookmarks."""
from datetime import timedelta
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
from .models import Attempt, Bookmark, MockTest, Question
from .services import billing, study
from .views import live

NEGATIVE = {"0": 0, "0.25": 0.25, "0.33": 1 / 3}
GRACE = timedelta(seconds=30)  # slow mobile networks


@login_required
def mock_start(request, paper_id):
    ids = list(live().filter(paper_id=paper_id).values_list("id", flat=True))
    if not ids:
        return redirect("home")
    paper = Question.objects.select_related("paper").get(pk=ids[0]).paper
    running = MockTest.objects.filter(user=request.user, paper=paper, finished=None).first()
    if running:
        return redirect("mock", running.pk)
    allowed = billing.full_access(request.user, paper)
    if request.method == "POST" and allowed:
        try:
            minutes = min(max(int(request.POST["minutes"]), 1), 300)
        except (KeyError, ValueError):
            minutes = len(ids)
        test = MockTest.objects.create(user=request.user, paper=paper, question_ids=ids, minutes=minutes,
                                       negative=NEGATIVE.get(request.POST.get("negative"), 0))
        return redirect("mock", test.pk)
    return render(request, "core/mock_start.html", {"paper": paper, "total": len(ids), "allowed": allowed})


def _questions(test):
    rows = live().in_bulk(test.question_ids)
    return [rows[i] for i in test.question_ids if i in rows]


def finish(test):
    with transaction.atomic():
        test = MockTest.objects.select_for_update().get(pk=test.pk)
        if test.finished:
            return test
        attempts = []
        for q in _questions(test):
            chosen = test.answers.get(str(q.pk))
            if not chosen:
                continue
            ok = chosen == q.correct
            test.correct += ok
            test.wrong += not ok
            study.record(test.user_id, q, ok)
            attempts.append(Attempt(user_id=test.user_id, question=q, chosen=chosen, is_correct=ok))
        Attempt.objects.bulk_create(attempts)
        test.finished = min(timezone.now(), test.deadline)
        test.save()
    return test


@login_required
def mock(request, test_id):
    test = get_object_or_404(MockTest, pk=test_id, user=request.user)
    if not test.finished and timezone.now() > test.deadline + GRACE:
        test = finish(test)
    qs = _questions(test)
    if not billing.full_access(request.user, test.paper):
        return render(request, "core/locked.html", {"exam": test.paper.exams.filter(active=True).first()})
    if test.finished:
        rows = [(n, q, test.answers.get(str(q.pk))) for n, q in enumerate(qs, 1)]
        return render(request, "core/mock_result.html", {
            "test": test, "rows": rows, "skipped": len(qs) - test.correct - test.wrong})
    for q in qs:
        q.chosen = test.answers.get(str(q.pk))
    left = max(int((test.deadline - timezone.now()).total_seconds()), 0)
    return render(request, "core/mock.html", {"test": test, "questions": qs, "left": left})


@login_required
@require_POST
def mock_save(request, test_id):
    """Each tap is saved at once, so a closed tab or dead phone loses nothing."""
    with transaction.atomic():
        test = get_object_or_404(MockTest.objects.select_for_update(), pk=test_id, user=request.user)
        if test.finished or timezone.now() > test.deadline + GRACE:
            return JsonResponse({"error": "Time is over."}, status=400)
        qid, choice = request.POST.get("q", ""), request.POST.get("choice", "")
        q = live().filter(pk=qid).first() if qid.isdigit() else None
        if not q or q.pk not in test.question_ids or (choice and choice not in [o["label"] for o in q.options]):
            return JsonResponse({"error": "Bad answer."}, status=400)
        if choice:
            test.answers[qid] = choice
        else:
            test.answers.pop(qid, None)
        test.save(update_fields=["answers"])
    return JsonResponse({"answered": len(test.answers)})


@login_required
@require_POST
def mock_submit(request, test_id):
    finish(get_object_or_404(MockTest, pk=test_id, user=request.user))
    return redirect("mock", test_id)


@login_required
@require_POST
def bookmark(request, qid):
    q = get_object_or_404(live(), pk=qid)
    row, made = Bookmark.objects.get_or_create(user=request.user, question=q)
    if not made:
        row.delete()
    return JsonResponse({"saved": made})
