from datetime import timedelta
from django.conf import settings
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import UserCreationForm
from django.db.models import Count, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.utils import timezone
from django.views.decorators.http import require_POST
from .models import Addition, Attempt, Doubt, Exam, Question
from .services import insight as insights

LIVE = Q(published=True, paper__exam__active=True)


def home(request):
    exams = Exam.objects.filter(active=True).annotate(
        total=Count("papers__questions", filter=Q(papers__questions__published=True))).order_by("name")
    return render(request, "core/home.html", {"exams": exams})


def signup(request):
    form = UserCreationForm(request.POST or None)
    if form.is_valid():
        login(request, form.save())
        return redirect("home")
    return render(request, "registration/signup.html", {"form": form})


def exam(request, slug):
    e = get_object_or_404(Exam, slug=slug, active=True)
    papers = e.papers.annotate(total=Count("questions", filter=Q(questions__published=True))).filter(total__gt=0)
    return render(request, "core/exam.html", {"exam": e, "papers": papers})


@login_required
def start(request, paper_id):
    """Resume at the first unattempted question."""
    qs = Question.objects.filter(LIVE, paper_id=paper_id)
    done = Attempt.objects.filter(user=request.user, question__paper_id=paper_id).values("question_id")
    q = qs.exclude(id__in=done).first() or qs.first()
    return redirect("question", q.id) if q else redirect("home")


def _get(qid):
    return get_object_or_404(Question.objects.select_related("paper__exam"), LIVE, id=qid)


def _attempted(user, q):
    return Attempt.objects.filter(user=user, question=q).exists()


@login_required
def question(request, qid):
    q = _get(qid)
    ids = list(Question.objects.filter(LIVE, paper=q.paper).values_list("id", flat=True))
    i = ids.index(q.id)
    return render(request, "core/question.html", {
        "q": q, "position": i + 1, "total": len(ids),
        "prev": ids[i - 1] if i else None, "next": ids[i + 1] if i + 1 < len(ids) else None})


@login_required
@require_POST
def answer(request, qid):
    q = _get(qid)
    chosen = request.POST.get("chosen", "")
    if chosen not in [o["label"] for o in q.options]:
        return JsonResponse({"error": "Choose an option"}, status=400)
    ok = chosen == q.correct
    Attempt.objects.create(user=request.user, question=q, chosen=chosen, is_correct=ok)
    doubt = q.review_note.removeprefix("Doubtful: ") if q.review_note.startswith("Doubtful: ") else ""
    return JsonResponse({"correct": q.correct, "ok": ok, "official": q.official, "doubt": doubt})


def _note_context(request, qid):
    """The same note for every student. Staff can preview it before publishing."""
    staff = request.user.is_staff
    q = (get_object_or_404(Question.objects.select_related("paper__exam"), id=qid)
         if staff else _get(qid))
    row = getattr(q, "insight", None)
    if not (staff or _attempted(request.user, q)) or not row or row.status != "done":
        return {"q": q, "missing": True}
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
    return render(request, "core/note.html", _note_context(request, qid))


@login_required
@require_POST
def ask(request, qid):
    q = _get(qid)
    text = request.POST.get("ask", "").strip()[:600]
    row = getattr(q, "insight", None)
    if not text or not _attempted(request.user, q) or not row or row.status != "done":
        return JsonResponse({"error": "Answer the question and open the note first."}, status=400)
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
    doubt.reusable = r["relevant"] and r["confidence"] == "high"
    doubt.save()
    out = {"reply": r["reply"], "message": "", "html": ""}
    if r["already_in_note"]:
        out["message"] = f"This is already in the note: {r['where']}"
    elif r["relevant"] and r["blocks"] and q.additions.count() < 40:
        live = settings.NOTE_AUTO_ADD and r["confidence"] == "high"
        extra = Addition.objects.create(question=q, title=r["title"][:200], blocks=r["blocks"],
                                        status="live" if live else "pending")
        if live:
            out["message"] = "Added to this question's note."
            out["html"] = render_to_string("core/_addition.html", {"a": extra})
        else:
            out["message"] = "A teacher will check this before adding it to the note."
    return JsonResponse(out)


@login_required
def revise(request):
    """Questions whose latest attempt was wrong, plus accuracy by topic."""
    latest = {}
    for a in Attempt.objects.filter(user=request.user).select_related("question__paper").order_by("at"):
        latest[a.question_id] = a
    topics = {}
    for a in latest.values():
        t = topics.setdefault(a.question.topic or "General", [0, 0])
        t[0] += a.is_correct
        t[1] += 1
    rows = sorted(((n, r, t, round(100 * r / t)) for n, (r, t) in topics.items()), key=lambda x: x[3])
    wrong = [a.question for a in latest.values() if not a.is_correct and a.question.published]
    return render(request, "core/revise.html", {"wrong": wrong, "topics": rows})
