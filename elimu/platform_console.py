"""Platform console for the platform owner (superuser), inside the Django admin site.
Shows every school's subscription and health using counts only. No learner, fee or mark details appear here."""
import datetime as dt
from collections import defaultdict
from decimal import Decimal

from django.contrib import admin
from django.db.models import Count, Max, Q, Sum
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils import timezone

from .audit import log_event
from .models import AuditLog, LearnerProfile, SchoolTenant, SubscriptionPayment, TenantMembership

SOON_DAYS = 7


def _status(paid_until, now):
    if paid_until is None:
        return "NEVER", "Never paid", 0
    left = (paid_until - now).total_seconds() / 86400
    if left <= 0:
        return "EXPIRED", "Expired", 0
    days = int(left) + (0 if left == int(left) else 1)
    return ("SOON", "Expiring soon", days) if left <= SOON_DAYS else ("ACTIVE", "Active", days)


def school_rows(now=None):
    now = now or timezone.now()
    tenants = list(SchoolTenant.objects.all())
    learners = dict(LearnerProfile.objects.values_list("tenant_id").annotate(n=Count("id")))
    staff, parents = defaultdict(int), defaultdict(int)
    for tid, role, n in TenantMembership.objects.filter(is_active=True).values_list("tenant_id", "role").annotate(n=Count("id")):
        (parents if role == "PARENT" else staff)[tid] += n
    last_act = dict(AuditLog.objects.filter(tenant_id__isnull=False).values_list("tenant_id").annotate(t=Max("created_at")))
    last_pay = {}
    for p in SubscriptionPayment.objects.order_by("created_at"):
        last_pay[p.tenant_id] = p
    principals = defaultdict(list)
    for m in TenantMembership.objects.filter(role="PRINCIPAL", is_active=True).select_related("user"):
        principals[m.tenant_id].append(m.user)
    rows = []
    for t in tenants:
        code, label, days = _status(t.paid_until, now)
        lp = last_pay.get(t.id)
        rows.append({"id": str(t.id), "name": t.name, "knec_code": t.knec_code, "status": code, "status_label": label, "days_left": days,
                     "paid_until": t.paid_until, "fee": t.subscription_fee_kes, "learners": learners.get(t.id, 0), "staff": staff[t.id], "parents": parents[t.id],
                     "last_activity": last_act.get(t.id), "last_receipt": lp.mpesa_receipt if lp else "", "last_payment_on": lp.created_at if lp else None,
                     "principals": [{"username": u.username, "last_login": u.last_login} for u in principals[t.id]],
                     "pay_url": reverse("admin:elimu_subscriptionpayment_add") + f"?tenant={t.id}",
                     "school_url": reverse("admin:elimu_schooltenant_change", args=[t.id])})
    order = {"EXPIRED": 0, "NEVER": 1, "SOON": 2, "ACTIVE": 3}
    rows.sort(key=lambda r: (order[r["status"]], r["paid_until"] or now, r["name"]))
    return rows


def admin_memberships():
    return list(TenantMembership.objects.filter(Q(user__is_superuser=True) | Q(user__is_staff=True)).select_related("user", "tenant"))


def console(request):
    now = timezone.now()
    rows = school_rows(now)
    paying = [r for r in rows if r["status"] in ("ACTIVE", "SOON")]
    month_ago = now - dt.timedelta(days=30)
    revenue = SubscriptionPayment.objects.filter(created_at__gte=month_ago).aggregate(s=Sum("amount_kes"))["s"] or Decimal("0")
    summary = {"schools": len(rows), "active": len(paying), "soon": sum(r["status"] == "SOON" for r in rows),
               "expired": sum(r["status"] in ("EXPIRED", "NEVER") for r in rows), "learners": sum(r["learners"] for r in rows),
               "revenue_30d": revenue, "expected_monthly": sum((r["fee"] for r in paying), Decimal("0"))}
    log_event(action="PLATFORM_CONSOLE_VIEWED", object_type="Platform", request=request, metadata={})
    ctx = {**admin.site.each_context(request), "title": "Platform console", "rows": rows, "summary": summary, "admin_members": admin_memberships(),
           "no_principal": [r["name"] for r in rows if not r["principals"]]}
    return TemplateResponse(request, "admin/platform_console.html", ctx)


def install(site):
    """Add /platform/ to the admin site and a link to it on the admin home page."""
    original = site.get_urls

    def get_urls():
        return [path("platform/", site.admin_view(console), name="platform-console")] + original()

    site.get_urls = get_urls
    site.index_template = "admin/platform_index.html"