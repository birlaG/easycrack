from django.db import migrations


def price_demo(apps, schema_editor):
    """So an existing demo shows the Plans and payment flow without setting anything."""
    apps.get_model("core", "Exam").objects.filter(slug="bihar-adae", price=0).update(price=199)


class Migration(migrations.Migration):
    dependencies = [("core", "0008_mobile_profile")]
    operations = [migrations.RunPython(price_demo, migrations.RunPython.noop)]
