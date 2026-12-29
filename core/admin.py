from django.contrib import admin
from django.db import transaction
from django.utils.html import format_html
from .models import Addition, Exam, Material, Paper, Question, Insight, Concept
from .tasks import process_material, process_paper, build_insight, extend_note


@admin.register(Exam)
class ExamAdmin(admin.ModelAdmin):
    list_display = ["name", "language", "active"]
    prepopulated_fields = {"slug": ["name"]}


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
    list_display = ["title", "exam", "kind", "status", "error"]
    list_filter = ["exam", "kind", "status"]
    actions = ["reprocess", "add_to_notes"]

    @admin.action(description="Add new points to existing notes (keeps the old note)")
    def add_to_notes(self, request, queryset):
        jobs = 0
        for m in queryset.filter(status="done"):
            notes = Question.objects.filter(insight__status="done")
            if m.exam_id:
                notes = notes.filter(paper__exam_id=m.exam_id)
            for pk in notes.values_list("pk", flat=True):
                extend_note.delay(pk, m.pk)
                jobs += 1
        self.message_user(request, f"Checking {jobs} notes. New points appear under Additions.")


@admin.register(Paper)
class PaperAdmin(Processed):
    task = process_paper
    watched = ("file", "answer_key")
    list_display = ["title", "exam", "year", "status", "published_count", "error"]
    list_filter = ["exam", "year", "status"]

    @admin.display(description="Published")
    def published_count(self, p):
        return f"{p.questions.filter(published=True).count()} / {p.questions.count()}"


@admin.register(Question)
class QuestionAdmin(admin.ModelAdmin):
    list_display = ["__str__", "short", "correct", "official", "published", "ai_status", "warning", "open_note"]
    list_filter = ["published", "official", "paper__exam", "paper"]
    search_fields = ["text", "topic"]
    list_select_related = ["paper", "insight"]
    actions = ["publish", "unpublish", "regenerate"]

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
    list_display = ["question", "status", "error"]
    list_filter = ["status"]


@admin.register(Addition)
class AdditionAdmin(admin.ModelAdmin):
    list_display = ["title", "question", "status", "at"]
    list_editable = ["status"]
    list_filter = ["status", "question__paper"]


admin.site.register(Concept, search_fields=["name"])
