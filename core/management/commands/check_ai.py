from django.conf import settings
from django.core.management.base import BaseCommand
from core.services import llm

SCHEMA = {"type": "object", "properties": {"answer": {"type": "integer"}},
          "required": ["answer"], "additionalProperties": False}


class Command(BaseCommand):
    help = "Send one tiny question to every AI model in the chain and report which ones work."

    def handle(self, *args, **options):
        ready = llm.chain()
        for entry in settings.AI_CHAIN:
            if entry.endswith(":"):
                continue  # local model not named
            if entry not in ready:
                self.stdout.write(f"--      {entry}  (no key)")
                continue
            try:
                text = llm._call(entry, "Answer in JSON.", [{"type": "text", "text": "What is 2 + 3?"}],
                                 2000, "low", SCHEMA)
                llm._parse(text, SCHEMA)
                self.stdout.write(self.style.SUCCESS(f"OK      {entry}"))
            except Exception as e:
                self.stdout.write(self.style.ERROR(f"FAILED  {entry}  {str(e)[:200]}"))
