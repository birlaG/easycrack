"""Syllabus page (weightage and tracker), topic practice and today's revision."""
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from .models import Exam, Review, Topic
from .services import billing, study
from .views import live


def _paid(user, exam):
    """Tracker and revision belong to the paid pass (everything is open for a free exam)."""
    return user.is_authenticated and (not billing.payments_on() or not exam.price
                                      or user.is_staff or billing.owns(user, exam))


def syllabus(request, slug):
    exam = get_object_or_404(Exam, slug=slug, active=True)
    qs = live().filter(paper__exams=exam)
    rows = list(qs.values_list("id", "paper__year", "topics__id", "topics__exam_id"))
    years = sorted({year for _, year, _, _ in rows}, reverse=True)
    by_topic = {}
    for qid, year, topic_id, exam_id in rows:
        if exam_id == exam.pk:
            by_topic.setdefault(topic_id, []).append((qid, year))
    paid = _paid(request.user, exam)
    answers = study.latest_answers(request.user, [r[0] for r in rows]) if paid else {}
    topics = list(exam.topics.all())
    for t in topics:
        mine = by_topic.get(t.pk, [])
        t.total = len(mine)
        t.years = [sum(y == year for _, y in mine) for year in years]
        done = [answers[q] for q, _ in mine if q in answers]
        t.done, t.accuracy = len(done), round(100 * sum(done) / len(done)) if done else 0
        t.state = "new" if not done else "weak" if t.accuracy < 60 else "strong"
    total = len({r[0] for r in rows}) or 1
    ranked = sorted(topics, key=lambda t: -t.total)
    for t in ranked:
        t.share = round(100 * t.total / total)
    return render(request, "core/syllabus.html", {
        "exam": exam, "years": years, "ranked": ranked, "topics": topics, "paid": paid,
        "covered": sum(bool(t.done) for t in topics)})


@login_required
def topic(request, slug, topic_id):
    exam = get_object_or_404(Exam, slug=slug, active=True)
    t = get_object_or_404(Topic, pk=topic_id, exam=exam)
    request.session["exam"] = exam.slug  # free questions are counted against this exam
    qs = list(live().filter(topics=t).select_related("paper").order_by("-paper__year", "paper_id", "number"))
    answers = study.latest_answers(request.user, [q.pk for q in qs])
    for q in qs:
        q.state = {True: "right", False: "miss"}.get(answers.get(q.pk), "")
        q.open = billing.may_read(request.user, q)  # text of locked questions stays hidden
    return render(request, "core/topic.html", {"exam": exam, "topic": t, "questions": qs})


def due_reviews(user):
    """(questions to revise today, how many are waiting behind a lock)"""
    visible = set(live().values_list("pk", flat=True))
    rows = Review.objects.filter(user=user, due__lte=timezone.localdate(), question_id__in=visible
                                 ).select_related("question__paper")
    ready, locked = [], 0
    for r in rows:
        exams = r.question.paper.exams.filter(active=True)
        if any(_paid(user, e) for e in exams):
            ready.append(r.question)
        else:
            locked += 1
    return ready, locked
