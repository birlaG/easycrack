from django.apps import AppConfig
class CoreConfig(AppConfig):
    name = "core"
    verbose_name = "Exam content"

    def ready(self):
        from . import device  # noqa: F401  registers the login signal
