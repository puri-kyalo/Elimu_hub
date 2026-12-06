"""List platform administrators (superusers and staff) who still belong to a school.

    python manage.py check_admin_memberships               # report only
    python manage.py check_admin_memberships --deactivate  # also switch those memberships off (nothing is deleted)
"""
from django.core.management.base import BaseCommand
from django.db.models import Q

from elimu.models import TenantMembership


class Command(BaseCommand):
    help = "Find administrator accounts that are members of a school."

    def add_arguments(self, parser):
        parser.add_argument("--deactivate", action="store_true", help="Switch these memberships off (they are kept, not deleted).")

    def handle(self, *args, **opts):
        qs = TenantMembership.objects.filter(Q(user__is_superuser=True) | Q(user__is_staff=True)).select_related("user", "tenant")
        if not qs:
            self.stdout.write(self.style.SUCCESS("Good: no administrator account belongs to any school."))
            return
        for m in qs:
            self.stdout.write(f"{m.user.username}  ->  {m.tenant.name}  ({m.role}, {'active' if m.is_active else 'already off'})")
        if opts["deactivate"]:
            n = qs.filter(is_active=True).update(is_active=False)
            self.stdout.write(self.style.WARNING(f"Switched off {n} membership(s). Create an ordinary account for each person who needs school access."))
        else:
            self.stdout.write(self.style.WARNING("Run again with --deactivate to switch these off."))