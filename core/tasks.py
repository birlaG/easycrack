import logging
from celery import shared_task
from .models import Exam, Insight, Material, Paper, Question
from .services import ingest, insight, syllabus


def _track(row, work):
    type(row).objects.filter(pk=row.pk).update(status="processing", error="")
    try:
        work()
    except Exception as e:  # shown to the admin, who can retry
        type(row).objects.filter(pk=row.pk).update(status="failed", error=str(e)[:1000])
        return False
    type(row).objects.filter(pk=row.pk).update(status="done")
    return True


@shared_task
def process_material(pk):
    m = Material.objects.get(pk=pk)
    _track(m, lambda: ingest.index_material(m))


@shared_task
def process_paper(pk):
    p = Paper.objects.get(pk=pk)
    found = []
    if _track(p, lambda: found.extend(ingest.import_paper(p))):
        for exam_pk in p.exams.filter(topics__isnull=False).values_list("pk", flat=True).distinct():
            tag_topics.delay(exam_pk)
        for q in found if p.file else []:
            if not Insight.objects.filter(question=q, status="done").exists():
                build_insight.delay(q.pk)


@shared_task(rate_limit="20/m")
def build_insight(pk):
    q = Question.objects.select_related("paper").get(pk=pk)
    row, _ = Insight.objects.get_or_create(question=q)
    _track(row, lambda: insight.build(q))


@shared_task(rate_limit="20/m")
def extend_note(question_pk, material_pk):
    q = Question.objects.select_related("paper", "insight").get(pk=question_pk)
    try:
        insight.extend(q, Material.objects.get(pk=material_pk))
    except Exception:  # the note stays as it was; running the action again retries
        logging.getLogger(__name__).exception("Could not extend note %s", question_pk)


def _syllabus(pk, work):
    Exam.objects.filter(pk=pk).update(syllabus_status="processing", syllabus_error="")
    try:
        work(Exam.objects.get(pk=pk))
    except Exception as e:  # shown to the admin, who can retry
        Exam.objects.filter(pk=pk).update(syllabus_status="failed", syllabus_error=str(e)[:1000])
        return
    Exam.objects.filter(pk=pk).update(syllabus_status="done")


@shared_task
def process_syllabus(pk):
    def work(exam):
        syllabus.extract(exam)
        syllabus.tag(exam)
    _syllabus(pk, work)


@shared_task
def tag_topics(pk):
    _syllabus(pk, syllabus.tag)
