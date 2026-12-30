from django.db import migrations, models


def copy_links(apps, schema_editor):
    for paper in apps.get_model("core", "Paper").objects.all():
        paper.exams.add(paper.exam_id)
    for material in apps.get_model("core", "Material").objects.all():
        if material.exam_id:
            material.exams.add(material.exam_id)
        else:
            material.all_exams = True
            material.save(update_fields=["all_exams"])


class Migration(migrations.Migration):
    dependencies = [("core", "0003_append_and_reuse")]
    operations = [
        migrations.AddField("material", "all_exams",
                            models.BooleanField(default=False, verbose_name="Use for every exam")),
        migrations.AddField("material", "exams",
                            models.ManyToManyField(blank=True, related_name="materials", to="core.exam")),
        migrations.AddField("paper", "exams",
                            models.ManyToManyField(blank=True, related_name="shared_papers", to="core.exam")),
        migrations.AddField("paper", "language", models.CharField(
            blank=True, max_length=40, help_text="Language of the notes. Empty = language of its first exam")),
        migrations.RunPython(copy_links, migrations.RunPython.noop),
        migrations.RemoveField("material", "exam"),
        migrations.RemoveField("paper", "exam"),
        migrations.AlterField("paper", "exams", models.ManyToManyField(
            blank=True, related_name="papers", to="core.exam",
            help_text="One paper can be in many exams. Questions and notes are shared.")),
    ]
