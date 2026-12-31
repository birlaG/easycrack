from datetime import timedelta
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.utils import timezone
from django.views.decorators.http import require_POST
from .models import Addition, Attempt, Bookmark, Doubt, Exam, MockTest, Paper, Profile, Question
from .services import billing, insight as insights, llm, study



def live():
    """Published questions of papers that sit in at least one active exam (no duplicate rows)."""
    return Question.objects.filter(published=True,
                                   paper__in=Paper.objects.filter(exams__active=True).values("pk"))


def _solved(user, **where):
    if not user.is_authenticated:
        return {}
    rows = Attempt.objects.filter(user=user, **where).order_by("at")
    return {qid: ok for qid, ok in rows.values_list("question_id", "is_correct")}


def home(request):
    """Visitors get the landing page; students get their study desk."""
    exams = list(Exam.objects.filter(active=True).annotate(
        total=Count("papers__questions", filter=Q(papers__questions__published=True)),
        sets=Count("papers", filter=Q(papers__questions__published=True), distinct=True)).order_by("name"))
    user = request.user
    if not user.is_authenticated:
        sample = (live().filter(insight__status="done", image="").exclude(review_note__startswith="Doubtful")
                  .select_related("paper", "insight").order_by("paper_id", "number").first())
        return render(request, "core/landing.html", {"exams": exams, "sample": sample})

    from .learn import due_reviews  # learn imports this module
    profile = Profile.objects.filter(user=user).first()
    solved = _solved(user, question__in=live())
    for e in exams:
        ids = set(live().filter(paper__exams=e).values_list("pk", flat=True))
        e.done = len(ids & solved.keys())
        e.pct = round(100 * e.done / e.total) if e.total else 0
        e.owned = billing.owns(user, e)
        e.topic_count = e.topics.count()
    # Bought exams first, then the one the student is preparing for.
    target = profile.target_exam_id if profile else None
    exams.sort(key=lambda e: (not e.owned, e.pk != target, e.name))
    last = Attempt.objects.filter(user=user, question__in=live()).select_related("question__paper").order_by("-at", "-pk").first()
    return render(request, "core/home.html", {
        "exams": exams, "name": profile.name if profile else "", "solved": len(solved),
        "accuracy": round(100 * sum(solved.values()) / len(solved)) if solved else 0,
        "last": last.question.paper if last else None, "due": len(due_reviews(user)[0])})


def exam(request, slug):
    e = get_object_or_404(Exam, slug=slug, active=True)
    request.session["exam"] = e.slug  # a shared paper shows the exam the student came from
    papers = list(e.papers.annotate(total=Count("questions", filter=Q(questions__published=True))).filter(total__gt=0))
    solved = _solved(request.user, question__paper__in=papers, question__published=True)
    done = dict.fromkeys([p.pk for p in papers], 0)
    for paper_id in Question.objects.filter(pk__in=solved).values_list("paper_id", flat=True):
        done[paper_id] += 1
    for p in papers:
        p.done, p.pct = done[p.pk], round(100 * done[p.pk] / p.total)
    user = request.user
    owned = user.is_authenticated and billing.owns(user, e)
    locked = billing.payments_on() and bool(e.price) and not owned and not user.is_staff
    return render(request, "core/exam.html", {
        "exam": e, "papers": papers, "owned": owned, "locked": locked,
        "left": billing.free_left(user, e) if locked and user.is_authenticated else e.free_questions})


@login_required
def start(request, paper_id):
    """Resume at the first unattempted question."""
    qs = live().filter(paper_id=paper_id)
    done = Attempt.objects.filter(user=request.user, question__paper_id=paper_id).values("question_id")
    q = qs.exclude(id__in=done).first() or qs.first()
    return redirect("question", q.id) if q else redirect("home")


def _get(qid):
    return get_object_or_404(live().select_related("paper"), id=qid)


def _attempted(user, q):
    return Attempt.objects.filter(user=user, question=q).exists()


def _exam(request, q):
    """The exam the student came from, for breadcrumbs and free-question counting."""
    exams = q.paper.exams.filter(active=True)
    return exams.filter(slug=request.session.get("exam", "")).first() or exams.order_by("pk").first()


@login_required
def question(request, qid):
    q = _get(qid)
    ids = list(live().filter(paper=q.paper).values_list("id", "number"))
    i = [pk for pk, _ in ids].index(q.id)
    current = _exam(request, q)
    if not billing.may_see(request.user, q, current):
        return render(request, "core/locked.html", {"exam": current, "q": q})
    solved = _solved(request.user, question__paper=q.paper)
    grid = [(pk, number, {True: "good", False: "bad"}.get(solved.get(pk), "")) for pk, number in ids]
    return render(request, "core/question.html", {
        "q": q, "exam": current, "grid": grid, "position": i + 1, "total": len(ids),
        "free": None if billing.full_access(request.user, q.paper) else billing.free_left(request.user, current),
        "saved": Bookmark.objects.filter(user=request.user, question=q).exists(),
        "prev": ids[i - 1][0] if i else None, "next": ids[i + 1][0] if i + 1 < len(ids) else None})


@login_required
@require_POST
def answer(request, qid):
    q = _get(qid)
    chosen = request.POST.get("chosen", "")
    if chosen not in [o["label"] for o in q.options]:
        return JsonResponse({"error": "Choose an option"}, status=400)
    if not billing.use(request.user, q, _exam(request, q)):
        return JsonResponse({"error": "Your free questions for this exam are finished. Reload to unlock it."}, status=402)
    ok = chosen == q.correct
    Attempt.objects.create(user=request.user, question=q, chosen=chosen, is_correct=ok)
    study.record(request.user.pk, q, ok)
    doubt = q.review_note.removeprefix("Doubtful: ") if q.review_note.startswith("Doubtful: ") else ""
    return JsonResponse({"correct": q.correct, "ok": ok, "official": q.official, "doubt": doubt,
                         "left": None if billing.full_access(request.user, q.paper)
                         else billing.free_left(request.user, _exam(request, q))})


def _note_context(request, qid):
    """The same note for every student. Staff can preview it before publishing."""
    staff = request.user.is_staff
    q = (get_object_or_404(Question.objects.select_related("paper"), id=qid)
         if staff else _get(qid))
    row = getattr(q, "insight", None)
    if not (staff or _attempted(request.user, q)) or not row or row.status != "done":
        return {"q": q, "missing": True}
    if not billing.may_read(request.user, q):
        return {"q": q, "locked": True, "exam": _exam(request, q)}
    d = row.data
    past = insights.history(q, d)
    for item in d["options"] + d["sections"]:
        item["history"] = past.get(item["concept"], [])
    for o in d["options"]:
        o["right"] = o["label"] == q.correct
    for f in d["future_questions"]:
        f["choices"] = [(j == f["answer_index"], t) for j, t in enumerate(f["options"])]
    names = d["tested_concepts"] + [o["concept"] for o in d["options"]]
    asked = list({t.question_id: t for n in names for t in past.get(n, [])}.values())
    return {"q": q, "d": d, "asked": asked, "additions": q.additions.filter(status="live"),
            "doubts": Doubt.objects.filter(user=request.user, question=q).order_by("at")}


@login_required
def related(request, qid):
    return render(request, "core/related.html", _note_context(request, qid))


@login_required
def note(request, qid):
    context = _note_context(request, qid)
    q = context["q"]
    exam = _exam(request, q)
    if exam and not billing.may_see(request.user, q, exam):  # do not show a locked question's text
        return render(request, "core/locked.html", {"exam": exam, "q": q})
    return render(request, "core/note.html", context)


@login_required
@require_POST
def ask(request, qid):
    q = _get(qid)
    text = request.POST.get("ask", "").strip()[:600]
    row = getattr(q, "insight", None)
    if not text or not _attempted(request.user, q) or not row or row.status != "done":
        return JsonResponse({"error": "Answer the question and open the note first."}, status=400)
    if not billing.may_read(request.user, q):
        return JsonResponse({"error": "Unlock this exam to ask doubts here."}, status=402)
    # Same doubt already answered for this question: reuse it, no AI cost.
    for old in Doubt.objects.filter(question=q, reusable=True):
        if insights.concept_key(old.ask) == insights.concept_key(text):
            Doubt.objects.create(user=request.user, question=q, ask=text, reply=old.reply, cached=True)
            return JsonResponse({"reply": old.reply, "message": "", "html": ""})
    since = timezone.now() - timedelta(days=1)
    if Doubt.objects.filter(user=request.user, cached=False, at__gte=since).count() >= settings.DOUBTS_PER_DAY:
        return JsonResponse({"error": "Daily doubt limit reached."}, status=429)
    doubt = Doubt.objects.create(user=request.user, question=q, ask=text)
    try:
        r = insights.solve_doubt(q, text)
    except Exception:
        doubt.delete()
        return JsonResponse({"error": "AI is busy. Please try again."}, status=502)
    doubt.reply = r["reply"]
    model = getattr(r, "model", "")
    sure = r["confidence"] == "high" and llm.trusted(model)
    doubt.reusable = r["relevant"] and sure
    doubt.save()
    out = {"reply": r["reply"], "message": "", "html": ""}
    if r["already_in_note"]:
        out["message"] = f"This is already in the note: {r['where']}"
    elif r["relevant"] and r["blocks"] and q.additions.count() < 40:
        live = settings.NOTE_AUTO_ADD and sure
        extra = Addition.objects.create(question=q, title=r["title"][:200], blocks=r["blocks"],
                                        model=model, status="live" if live else "pending")
        if live:
            out["message"] = "Added to this question's note."
            out["html"] = render_to_string("core/_addition.html", {"a": extra})
        else:
            out["message"] = "A teacher will check this before adding it to the note."
    return JsonResponse(out)


@login_required
def revise(request):
    """Progress report: activity, accuracy by topic, mistakes, bookmarks and mock tests."""
    latest, days = {}, {}
    today = timezone.localdate()
    for a in Attempt.objects.filter(user=request.user).select_related("question__paper").order_by("at"):
        latest[a.question_id] = a
        day = timezone.localdate(a.at)
        days[day] = days.get(day, 0) + 1
    topics = {}
    for a in latest.values():
        t = topics.setdefault(a.question.topic or "General", [0, 0])
        t[0] += a.is_correct
        t[1] += 1
    rows = sorted(((n, r, t, round(100 * r / t)) for n, (r, t) in topics.items()), key=lambda x: x[3])
    week = [(today - timedelta(days=i), days.get(today - timedelta(days=i), 0)) for i in range(6, -1, -1)]
    top = max(n for _, n in week) or 1
    streak, day = 0, today if today in days else today - timedelta(days=1)
    while day in days:
        streak, day = streak + 1, day - timedelta(days=1)
    from .learn import due_reviews  # learn imports this module
    due, due_locked = due_reviews(request.user)
    visible = set(live().values_list("pk", flat=True))
    return render(request, "core/revise.html", {
        "topics": rows, "solved": len(latest), "due": due, "due_locked": due_locked,
        "accuracy": round(100 * sum(a.is_correct for a in latest.values()) / len(latest)) if latest else 0,
        "streak": streak, "week": [(d, n, round(100 * n / top)) for d, n in week],
        "wrong": [a.question for a in latest.values() if not a.is_correct and a.question_id in visible],
        "marks": [b.question for b in Bookmark.objects.filter(user=request.user, question__in=visible)
                  .select_related("question__paper")],
        "mocks": MockTest.objects.filter(user=request.user).select_related("paper")[:10]})
