from django.core.management.base import BaseCommand

from elimu.sms import dispatch_pending


class Command(BaseCommand):
    help = "Send guardian SMS alerts that are still waiting (run it every few minutes in production)."

    def handle(self, *args, **options):
        self.stdout.write(f"Sent {dispatch_pending()} message(s).")