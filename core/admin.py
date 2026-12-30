from django import forms
from django.contrib import admin
from django.contrib.admin.widgets import FilteredSelectMultiple
from django.db import transaction
from django.utils.html import format_html
from .models import Addition, Concept, Exam, Insight, Material, Order, Paper, Profile, Question, Topic
from .tasks import process_material, process_paper, build_insight, extend_note, process_syllabus, tag_topics


class PaperChoices(forms.ModelMultipleChoiceField):
    def label_from_instance(self, p):
        return f"{p} · {p.questions.count()} Q · in: {p.exam_names}"


class ExamForm(forms.ModelForm):
    papers = PaperChoices(Paper.objects.prefetch_related("exams"), required=False,
                          widget=FilteredSelectMultiple("papers", False),
                          help_text="Move papers right to add them, left to remove them. Nothing is deleted.")
    copy_from = forms.ModelChoiceField(Exam.objects.all(), required=False, label="Also add all papers of",
                                       help_text="Quick start: take every paper another exam has.")
    materials = forms.ModelMultipleChoiceField(Material.objects.all(), required=False, label="Study material",
                                               widget=FilteredSelectMultiple("study material", False),
                                               help_text="Material marked 'every exam' is used anyway.")

    class Meta:
        model = Exam
        fields = ["name", "slug", "description", "language", "active", "price", "free_questions",
                  "syllabus", "syllabus_text"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.initial["papers"] = list(self.instance.papers.all())
            self.initial["materials"] = list(self.instance.materials.all())


@admin.register(Exam)
class ExamAdmin(admin.ModelAdmin):
    form = ExamForm
    list_display = ["name", "language", "active", "price", "free_questions", "paper_count", "topic_list", "syllabus_state"]
    prepopulated_fields = {"slug": ["name"]}
    search_fields = ["name"]

    def get_fields(self, request, obj=None):
        return ["name", "slug", "description", "language", "active", "price", "free_questions",
                "syllabus", "syllabus_text", "papers", "copy_from", "materials"]

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        exam, data = form.instance, form.cleaned_data
        exam.papers.set(data["papers"])
        if data["copy_from"]:
            exam.papers.add(*data["copy_from"].papers.all())
        exam.materials.set(data["materials"])
        if set(form.changed_data) & {"syllabus", "syllabus_text"} and (exam.syllabus or exam.syllabus_text.strip()):
            transaction.on_commit(lambda: process_syllabus.delay(exam.pk))
        elif set(form.changed_data) & {"papers", "copy_from"} and exam.topics.exists():
            transaction.on_commit(lambda: tag_topics.delay(exam.pk))

    actions = ["read_syllabus"]

    @admin.action(description="Read syllabus / tag new questions with topics")
    def read_syllabus(self, request, queryset):
        for e in queryset:
            if e.topics.exists():
                tag_topics.delay(e.pk)
            elif e.syllabus or e.syllabus_text.strip():
                process_syllabus.delay(e.pk)

    @admin.display(description="Topics")
    def topic_list(self, e):
        return format_html('<a href="/admin/core/topic/?exam__id__exact={}">{} topics</a>', e.pk, e.topics.count())

    @admin.display(description="Syllabus")
    def syllabus_state(self, e):
        return f"{e.get_syllabus_status_display()} {e.syllabus_error[:80]}"

    @admin.display(description="Papers")
    def paper_count(self, e):
        return e.papers.count()


class Processed(admin.ModelAdmin):
    """Upload -> process in the background. Status and errors show in the list."""
    task = None
    watched = ()
    readonly_fields = ["status", "error"]
    actions = ["reprocess"]

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if not change or set(form.changed_data) & set(self.watched):
            transaction.on_commit(lambda: self.task.delay(obj.pk))

    @admin.action(description="Process again")
    def reprocess(self, request, queryset):
        for row in queryset:
            self.task.delay(row.pk)


@admin.register(Material)
class MaterialAdmin(Processed):
    task = process_material
    watched = ("file", "pasted_text")
    list_display = ["title", "used_for", "kind", "status", "error"]
    list_filter = ["exams", "all_exams", "kind", "status"]
    filter_horizontal = ["exams"]
    actions = ["reprocess", "add_to_notes"]

    @admin.display(description="Used for")
    def used_for(self, m):
        return "Every exam" if m.all_exams else ", ".join(e.name for e in m.exams.all()) or "No exam yet"

    @admin.action(description="Add new points to existing notes (keeps the old note)")
    def add_to_notes(self, request, queryset):
        jobs = 0
        for m in queryset.filter(status="done"):
            notes = Question.objects.filter(insight__status="done")
            if not m.all_exams:
                notes = notes.filter(paper__exams__in=m.exams.all())
            for pk in notes.values_list("pk", flat=True).distinct():
                extend_note.delay(pk, m.pk)
                jobs += 1
        self.message_user(request, f"Checking {jobs} notes. New points appear under Additions.")


@admin.register(Paper)
class PaperAdmin(Processed):
    task = process_paper
    watched = ("file", "answer_key")
    list_display = ["title", "in_exams", "year", "status", "published_count", "error"]
    list_filter = ["exams", "year", "status"]
    search_fields = ["title"]
    filter_horizontal = ["exams"]

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related("exams")

    @admin.display(description="Exams")
    def in_exams(self, p):
        return p.exam_names

    def get_actions(self, request):
        """Tick papers, then 'Add to <exam>' or 'Remove from <exam>'."""
        actions = super().get_actions(request)
        for exam in Exam.objects.order_by("name"):
            for verb, word in (("add", "Add to"), ("remove", "Remove from")):
                def run(modeladmin, req, queryset, exam=exam, verb=verb, word=word):
                    getattr(exam.papers, verb)(*queryset)
                    modeladmin.message_user(req, f"{word} {exam.name}: {queryset.count()} paper(s) done.")
                name = f"{verb}_exam_{exam.pk}"
                actions[name] = (run, name, f"{word}: {exam.name}".replace("%", "%%"))
        return actions

    @admin.display(description="Published")
    def published_count(self, p):
        return f"{p.questions.filter(published=True).count()} / {p.questions.count()}"


@admin.register(Question)
class QuestionAdmin(admin.ModelAdmin):
    list_display = ["__str__", "short", "correct", "official", "published", "ai_status", "written_by", "warning", "open_note"]
    list_filter = ["published", "official", "insight__status", "insight__model", "paper__exams", "paper"]
    search_fields = ["text", "topic"]
    list_select_related = ["paper", "insight"]
    actions = ["publish", "unpublish", "regenerate"]
    filter_horizontal = ["topics"]

    def save_model(self, request, obj, form, change):
        edited = set(form.changed_data) & {"text", "options", "correct", "image"}
        if "correct" in edited:
            obj.official = True  # a teacher has confirmed it
        super().save_model(request, obj, form, change)
        if change and edited:  # never leave an explanation that contradicts the question
            Insight.objects.filter(question=obj).delete()
            obj.tags.all().delete()
            obj.additions.filter(status="live").update(status="pending")  # re-check old additions
            obj.doubt_set.update(reusable=False)
            transaction.on_commit(lambda: build_insight.delay(obj.pk))

    @admin.display(description="Note")
    def open_note(self, q):
        return format_html('<a href="/q/{}/note/">Read</a>', q.pk)

    @admin.display(description="Question")
    def short(self, q):
        return q.text[:70]

    @admin.display(description="AI")
    def ai_status(self, q):
        i = getattr(q, "insight", None)
        return f"{i.status} {i.error[:80]}" if i else "-"

    @admin.display(description="Written by")
    def written_by(self, q):
        i = getattr(q, "insight", None)
        return i.model if i and i.model else "-"

    @admin.display(description="Check")
    def warning(self, q):
        return format_html('<b style="color:#c00">{}</b>', q.review_note) if q.review_note else ""

    @admin.action(description="Publish (only those with an answer and explanation)")
    def publish(self, request, queryset):
        ok = queryset.exclude(correct="").filter(insight__status="done")
        n = ok.update(published=True)
        self.message_user(request, f"Published {n}; skipped {queryset.count() - n}.")

    @admin.action(description="Unpublish")
    def unpublish(self, request, queryset):
        queryset.update(published=False)

    @admin.action(description="Regenerate explanation (after editing or adding material)")
    def regenerate(self, request, queryset):
        for q in queryset:
            build_insight.delay(q.pk)


@admin.register(Insight)
class InsightAdmin(admin.ModelAdmin):
    list_display = ["question", "status", "model", "error"]
    list_filter = ["status", "model"]


@admin.register(Addition)
class AdditionAdmin(admin.ModelAdmin):
    list_display = ["title", "question", "status", "model", "at"]
    list_editable = ["status"]
    list_filter = ["status", "question__paper"]


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    """A record of money. Only the access switch can change."""
    list_display = ["user", "exam", "rupees", "created", "paid_at", "payment_id", "revoked"]
    list_filter = ["exam", "revoked"]
    search_fields = ["user__username", "razorpay_order_id", "payment_id"]
    readonly_fields = ["user", "exam", "amount", "razorpay_order_id", "payment_id", "paid_at"]

    @admin.display(description="₹")
    def rupees(self, o):
        return o.amount // 100

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Topic)
class TopicAdmin(admin.ModelAdmin):
    list_display = ["id", "subject", "name", "order", "exam", "question_count"]
    list_editable = ["subject", "name", "order"]
    list_filter = ["exam"]
    search_fields = ["name", "subject"]

    @admin.display(description="Questions")
    def question_count(self, t):
        return t.questions.count()


@admin.register(Profile)
class ProfileAdmin(admin.ModelAdmin):
    list_display = ["mobile", "name", "email", "target_exam", "user"]
    search_fields = ["mobile", "name", "email"]
    readonly_fields = ["user"]

    def has_add_permission(self, request):
        return False


admin.site.register(Concept, search_fields=["name"])
