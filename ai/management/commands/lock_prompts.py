"""python manage.py lock_prompts

Adds new prompt files to ai/prompts/versions.lock. Refuses to change the hash
of a released file: a released prompt is never edited, a new version is added.
"""
import json

from django.core.management.base import BaseCommand, CommandError

from ai import prompting


class Command(BaseCommand):
    help = "Record new prompt versions in ai/prompts/versions.lock (released ones never change)."

    def handle(self, *args, **options):
        lock = prompting.read_lock()
        changed = []
        for path in prompting.all_prompt_files():
            prompting.parse(path)  # refuse to lock a broken file
            name = path.relative_to(prompting.PROMPTS_DIR).as_posix()
            digest = prompting.file_hash(path)
            if name in lock and lock[name] != digest:
                changed.append(name)
            lock.setdefault(name, digest)
        if changed:
            raise CommandError(
                "Released prompt files were edited: " + ", ".join(changed)
                + ". Undo the edit and add the change as a new version instead."
            )
        prompting.LOCK_FILE.write_text(json.dumps(lock, indent=2, sort_keys=True) + "\n",
                                       encoding="utf-8")
        self.stdout.write(self.style.SUCCESS(f"versions.lock holds {len(lock)} prompt files"))
