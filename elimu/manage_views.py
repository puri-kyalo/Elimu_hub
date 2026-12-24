"""Principal self-service: accounts, class teachers, subject teachers, subjects and parent links for the principal's own school.
Every action is audited. Nothing here can touch another school, create a principal, or change an administrator."""
import re
import secrets

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from rest_framework.exceptions import MethodNotAllowed, NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from .attendance_views import GRADE_ORDER, STREAM_RE
from .audit import log_event
from .mpesa_fees import normalize_phone
from .models import ClassAssignment, GradeLevel, LearnerLink, LearnerProfile, ParentLink, PasswordFlag, Subject, SubjectAssignment, TenantMembership
from .principal_views import IsPrincipal

User = get_user_model()
R = TenantMembership.Role
CREATABLE = {R.TEACHER, R.HOD, R.BURSAR, R.ADMISSIONS_OFFICER, R.PARENT}
TEACHING = {R.TEACHER, R.HOD}
USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{2,29}$")
NAME_RE = re.compile(r"^[A-Za-z][A-Za-z '\-\.]{0,59}$")
ALPHABET = "abcdefghijkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def temp_password():
    for _ in range(20):
        pw = "".join(secrets.choice(ALPHABET) for _ in range(14))
        try:
            validate_password(pw)
            return pw
        except DjangoValidationError:
            continue
    raise RuntimeError("Could not generate a password")


def _tenant_member(tid, username, roles=None):
    mem = TenantMembership.objects.select_related("user").filter(tenant_id=tid, user__username=str(username or ""), is_active=True).first()
    if mem is None or (roles is not None and mem.role not in roles):
        raise ValidationError({"username": "No active person with that username and role in your school."})
    return mem


def _class_exists(tid, grade, stream):
    if grade not in GradeLevel.values:
        raise ValidationError({"grade": "Unknown grade."})
    if not STREAM_RE.match(str(stream or "")):
        raise ValidationError({"stream": "Invalid stream."})
    if not LearnerProfile.objects.filter(tenant_id=tid, grade=grade, stream=stream).exists():
        raise ValidationError({"stream": f"There are no learners in {grade} {stream} yet."})


def _only_in_this_school(target, tid):
    """Resetting a password or switching access off must never affect a person who also belongs to another school."""
    if target.is_superuser or target.is_staff:
        raise ValidationError({"username": "That is an administrator account."})
    if TenantMembership.objects.filter(user=target).exclude(tenant_id=tid).exists():
        raise ValidationError({"username": "That person also belongs to another school. Ask the platform administrator."})


class ManageSetupView(APIView):
    """Everything the management screen needs in one call."""
    permission_classes = [IsPrincipal]
    throttle_scope = "analytics"

    def get(self, request):
        tid = request.active_membership.tenant_id
        counts = {}
        for g, s in LearnerProfile.objects.filter(tenant_id=tid).values_list("grade", "stream"):
            counts[(g, s)] = counts.get((g, s), 0) + 1
        classes = [{"grade": g, "stream": s, "learners": n} for (g, s), n in sorted(counts.items(), key=lambda kv: (GRADE_ORDER.get(kv[0][0], 99), kv[0][1]))]
        nm = lambda u: u.get_full_name() or u.username
        people = list(TenantMembership.objects.filter(tenant_id=tid).select_related("user").order_by("role", "user__username"))
        links = {}
        for k in ParentLink.objects.filter(tenant_id=tid).select_related("learner"):
            links.setdefault(k.user_id, []).append({"link_id": k.id, "learner": k.learner.full_name, "admission_number": k.learner.admission_number, "relationship": k.relationship})
        return Response({
            "classes": classes,
            "subjects": [{"id": s.id, "name": s.name} for s in Subject.objects.filter(tenant_id=tid)],
            "teachers": [{"username": p.user.username, "name": nm(p.user), "role": p.role} for p in people if p.role in TEACHING and p.is_active],
            "class_teachers": [{"id": c.id, "grade": c.grade, "stream": c.stream, "name": nm(c.user), "username": c.user.username}
                               for c in sorted(ClassAssignment.objects.filter(tenant_id=tid).select_related("user"), key=lambda c: (GRADE_ORDER.get(c.grade, 99), c.stream))],
            "subject_teachers": [{"id": a.id, "grade": a.grade, "stream": a.stream, "subject": a.subject.name, "name": nm(a.user), "username": a.user.username}
                                 for a in sorted(SubjectAssignment.objects.filter(tenant_id=tid).select_related("user", "subject"),
                                                 key=lambda a: (GRADE_ORDER.get(a.grade, 99), a.stream, a.subject.name))],
            "accounts": [{"username": p.user.username, "name": nm(p.user), "role": p.role, "role_name": p.get_role_display(), "active": p.is_active,
                          "last_login": p.user.last_login.isoformat() if p.user.last_login else None,
                          "children": links.get(p.user_id, []) if p.role == R.PARENT else []} for p in people if p.role != R.LEARNER],
            "learner_accounts": [{"username": k.user.username, "name": k.learner.full_name, "admission_number": k.learner.admission_number,
                                  "grade": k.learner.grade, "stream": k.learner.stream,
                                  "active": TenantMembership.objects.filter(tenant_id=tid, user=k.user, is_active=True).exists()}
                                 for k in LearnerLink.objects.filter(tenant_id=tid).select_related("user", "learner").order_by("learner__grade", "learner__stream", "learner__full_name")[:300]],
            "creatable_roles": [{"value": r.value, "name": r.label} for r in (R.TEACHER, R.HOD, R.BURSAR, R.ADMISSIONS_OFFICER, R.PARENT)],
        })


class ManageUserView(APIView):
    permission_classes = [IsPrincipal]
    throttle_scope = "analytics"

    def post(self, request):
        tid = request.active_membership.tenant_id
        d = request.data
        username = str(d.get("username", "")).strip().lower()
        first, last = str(d.get("first_name", "")).strip(), str(d.get("last_name", "")).strip()
        role = str(d.get("role", ""))
        if not USERNAME_RE.match(username):
            raise ValidationError({"username": "Use 3 to 30 lowercase letters, numbers, dots, dashes or underscores."})
        if not (NAME_RE.match(first) and NAME_RE.match(last)):
            raise ValidationError({"first_name": "Enter the first and last name using letters only."})
        if role not in CREATABLE:
            raise ValidationError({"role": "Choose Teacher, Head of Department, Bursar, Admissions Officer or Parent."})
        if User.objects.filter(username__iexact=username).exists():
            raise ValidationError({"username": "That username is taken. Choose another."})
        pw = temp_password()
        try:
            with transaction.atomic():
                user = User.objects.create_user(username=username, password=pw, first_name=first, last_name=last)
                TenantMembership.objects.create(user=user, tenant_id=tid, role=role)
                PasswordFlag.objects.update_or_create(user=user, defaults={"must_change": True})
        except IntegrityError:
            raise ValidationError({"username": "That username is taken. Choose another."})
        log_event(action="USER_CREATED", object_type="User", object_id=username, request=request, tenant_id=tid, metadata={"role": role})
        return Response({"username": username, "role": role, "temporary_password": pw}, status=201)


class ManageUserActionView(APIView):
    """reset-password and active/inactive for one person in the principal's school."""
    permission_classes = [IsPrincipal]
    throttle_scope = "analytics"

    def _target(self, request, username):
        tid = request.active_membership.tenant_id
        mem = TenantMembership.objects.select_related("user").filter(tenant_id=tid, user__username=username).first()
        if mem is None:
            raise NotFound("No such person in your school.")
        if mem.user_id == request.user.id or mem.role == R.PRINCIPAL:
            raise ValidationError({"username": "You cannot change a principal's account here."})
        _only_in_this_school(mem.user, tid)
        return tid, mem

    def post(self, request, username, action):
        tid, mem = self._target(request, username)
        if action == "reset-password":
            pw = temp_password()
            mem.user.set_password(pw)
            mem.user.save(update_fields=["password"])
            PasswordFlag.objects.update_or_create(user=mem.user, defaults={"must_change": True})
            log_event(action="PASSWORD_RESET_BY_PRINCIPAL", object_type="User", object_id=username, request=request, tenant_id=tid, metadata={})
            return Response({"username": username, "temporary_password": pw})
        if action == "rename":
            first, last = str(request.data.get("first_name", "")).strip(), str(request.data.get("last_name", "")).strip()
            if not (NAME_RE.match(first) and NAME_RE.match(last)):
                raise ValidationError({"first_name": "Enter the first and last name using letters only."})
            mem.user.first_name, mem.user.last_name = first, last
            mem.user.save(update_fields=["first_name", "last_name"])
            log_event(action="USER_RENAMED", object_type="User", object_id=username, request=request, tenant_id=tid, metadata={})
            return Response({"username": username, "name": mem.user.get_full_name()})
        if action == "remove":
            # Takes the person out of THIS school: their assignments, parent links and membership go.
            # The login itself is deleted only if it has never been used and nothing else points at it;
            # otherwise it is switched off so marks, plans and the audit trail keep their author.
            with transaction.atomic():
                ClassAssignment.objects.filter(tenant_id=tid, user=mem.user).delete()
                SubjectAssignment.objects.filter(tenant_id=tid, user=mem.user).delete()
                ParentLink.objects.filter(tenant_id=tid, user=mem.user).delete()
                mem.delete()
            deleted = False
            user = mem.user
            if user.last_login is None and not TenantMembership.objects.filter(user=user).exists():
                try:
                    with transaction.atomic():
                        user.delete()
                    deleted = True
                except ProtectedError:
                    pass
            if not deleted and not TenantMembership.objects.filter(user=user).exists():
                user.is_active = False
                user.save(update_fields=["is_active"])
            log_event(action="USER_REMOVED", object_type="User", object_id=username, request=request, tenant_id=tid, metadata={"login_deleted": deleted})
            return Response({"username": username, "removed": True, "login_deleted": deleted})
        if action in ("deactivate", "activate"):
            mem.is_active = action == "activate"
            mem.save(update_fields=["is_active"])
            log_event(action="USER_ACTIVATED" if mem.is_active else "USER_DEACTIVATED", object_type="User", object_id=username, request=request, tenant_id=tid, metadata={})
            return Response({"username": username, "active": mem.is_active})
        raise NotFound()


class ManageSubjectView(APIView):
    permission_classes = [IsPrincipal]
    throttle_scope = "analytics"

    def post(self, request):
        tid = request.active_membership.tenant_id
        name = str(request.data.get("name", "")).strip()
        if not re.match(r"^[A-Za-z][A-Za-z0-9 &/\-\.]{1,63}$", name):
            raise ValidationError({"name": "Enter a subject name, for example Mathematics."})
        if Subject.objects.filter(tenant_id=tid, name__iexact=name).exists():
            raise ValidationError({"name": "That subject already exists."})
        s = Subject.objects.create(tenant_id=tid, name=name)
        log_event(action="SUBJECT_CREATED", object_type="Subject", object_id=str(s.id), request=request, tenant_id=tid, metadata={"name": name})
        return Response({"id": s.id}, status=201)


class ManageClassTeacherView(APIView):
    permission_classes = [IsPrincipal]
    throttle_scope = "analytics"

    def post(self, request, pk=None):
        if pk is not None:
            raise MethodNotAllowed("POST")
        tid = request.active_membership.tenant_id
        d = request.data
        mem = _tenant_member(tid, d.get("username"), TEACHING)
        _class_exists(tid, d.get("grade"), d.get("stream"))
        a, created = ClassAssignment.objects.get_or_create(tenant_id=tid, user=mem.user, grade=d["grade"], stream=d["stream"])
        if created:
            log_event(action="CLASS_TEACHER_ASSIGNED", object_type="Class", object_id=f"{a.grade}/{a.stream}", request=request, tenant_id=tid,
                      metadata={"teacher": mem.user.username})
        return Response({"id": a.id, "created": created}, status=201 if created else 200)

    def delete(self, request, pk=None):
        if pk is None:
            raise MethodNotAllowed("DELETE")
        tid = request.active_membership.tenant_id
        a = ClassAssignment.objects.select_related("user").filter(tenant_id=tid, pk=pk).first()
        if a is None:
            raise NotFound()
        log_event(action="CLASS_TEACHER_REMOVED", object_type="Class", object_id=f"{a.grade}/{a.stream}", request=request, tenant_id=tid, metadata={"teacher": a.user.username})
        a.delete()
        return Response(status=204)


class ManageSubjectTeacherView(APIView):
    permission_classes = [IsPrincipal]
    throttle_scope = "analytics"

    def post(self, request, pk=None):
        if pk is not None:
            raise MethodNotAllowed("POST")
        tid = request.active_membership.tenant_id
        d = request.data
        mem = _tenant_member(tid, d.get("username"), TEACHING)
        subject = Subject.objects.filter(tenant_id=tid, pk=d.get("subject_id") if str(d.get("subject_id", "")).isdigit() else 0).first()
        if subject is None:
            raise ValidationError({"subject_id": "Choose a subject from your school."})
        _class_exists(tid, d.get("grade"), d.get("stream"))
        a, created = SubjectAssignment.objects.get_or_create(tenant_id=tid, user=mem.user, subject=subject, grade=d["grade"], stream=d["stream"])
        if created:
            log_event(action="SUBJECT_TEACHER_ASSIGNED", object_type="Class", object_id=f"{a.grade}/{a.stream}", request=request, tenant_id=tid,
                      metadata={"teacher": mem.user.username, "subject": subject.name})
        return Response({"id": a.id, "created": created}, status=201 if created else 200)

    def delete(self, request, pk=None):
        if pk is None:
            raise MethodNotAllowed("DELETE")
        tid = request.active_membership.tenant_id
        a = SubjectAssignment.objects.select_related("user", "subject").filter(tenant_id=tid, pk=pk).first()
        if a is None:
            raise NotFound()
        log_event(action="SUBJECT_TEACHER_REMOVED", object_type="Class", object_id=f"{a.grade}/{a.stream}", request=request, tenant_id=tid,
                  metadata={"teacher": a.user.username, "subject": a.subject.name})
        a.delete()
        return Response(status=204)


class ManageParentLinkView(APIView):
    permission_classes = [IsPrincipal]
    throttle_scope = "analytics"

    def post(self, request, pk=None):
        if pk is not None:
            raise MethodNotAllowed("POST")
        tid = request.active_membership.tenant_id
        d = request.data
        mem = _tenant_member(tid, d.get("username"), {R.PARENT})
        learner = LearnerProfile.objects.filter(tenant_id=tid, admission_number=str(d.get("admission_number", "")).strip()).first()
        if learner is None:
            raise ValidationError({"admission_number": "No learner with that admission number in your school."})
        rel = str(d.get("relationship", "")).strip()[:40]
        link, created = ParentLink.objects.get_or_create(tenant_id=tid, user=mem.user, learner=learner, defaults={"relationship": rel})
        if created:
            log_event(action="PARENT_LINKED", object_type="LearnerProfile", object_id=learner.admission_number, request=request, tenant_id=tid,
                      metadata={"parent": mem.user.username})
        return Response({"id": link.id, "created": created}, status=201 if created else 200)

    def delete(self, request, pk=None):
        if pk is None:
            raise MethodNotAllowed("DELETE")
        tid = request.active_membership.tenant_id
        link = ParentLink.objects.select_related("user", "learner").filter(tenant_id=tid, pk=pk).first()
        if link is None:
            raise NotFound()
        log_event(action="PARENT_UNLINKED", object_type="LearnerProfile", object_id=link.learner.admission_number, request=request, tenant_id=tid,
                  metadata={"parent": link.user.username})
        link.delete()
        return Response(status=204)


class ManageLearnerAccountView(APIView):
    """Give a learner their own login, tied to their learner record. Reset and switch-off use the ordinary account actions."""
    permission_classes = [IsPrincipal]
    throttle_scope = "analytics"

    def post(self, request):
        tid = request.active_membership.tenant_id
        adm = str(request.data.get("admission_number", "")).strip()
        learner = LearnerProfile.objects.filter(tenant_id=tid, admission_number=adm).first()
        if learner is None:
            raise ValidationError({"admission_number": "No learner with that admission number in your school."})
        if LearnerLink.objects.filter(learner=learner).exists():
            raise ValidationError({"admission_number": "This learner already has a login."})
        username = str(request.data.get("username", "")).strip().lower() or adm.lower()
        if not USERNAME_RE.match(username):
            raise ValidationError({"username": "Use 3 to 30 lowercase letters, numbers, dots, dashes or underscores."})
        if User.objects.filter(username__iexact=username).exists():
            raise ValidationError({"username": "That username is taken. Choose another."})
        parts = learner.full_name.split()
        first, last = (parts[0] if parts else "")[:150], " ".join(parts[1:])[:150]
        pw = temp_password()
        try:
            with transaction.atomic():
                user = User.objects.create_user(username=username, password=pw, first_name=first, last_name=last)
                TenantMembership.objects.create(user=user, tenant_id=tid, role=R.LEARNER)
                LearnerLink.objects.create(tenant_id=tid, user=user, learner=learner)
                PasswordFlag.objects.update_or_create(user=user, defaults={"must_change": True})
        except IntegrityError:
            raise ValidationError({"username": "That username is taken. Choose another."})
        log_event(action="LEARNER_LOGIN_CREATED", object_type="LearnerProfile", object_id=learner.admission_number, request=request, tenant_id=tid, metadata={})
        return Response({"username": username, "temporary_password": pw}, status=201)

BULK_MAX = 300
PHONE_OK = re.compile(r"^254[17]\d{8}$")


def _free_username(*candidates):
    for c in candidates:
        if USERNAME_RE.match(c) and not User.objects.filter(username__iexact=c).exists():
            return c
    return None


def _split(full):
    parts = str(full or "").split()
    return (parts[0] if parts else "")[:150], " ".join(parts[1:])[:150]


class ManageBulkLoginsView(APIView):
    """One button for a whole class: a login for every learner who has none, and (optionally) one login per guardian, linked to all
    that guardian's children in the class. Each person gets their own random temporary password and must choose a new one at first
    sign-in. The passwords are returned once, in this reply, for printing. They are never stored readable or written to the audit log."""
    permission_classes = [IsPrincipal]
    throttle_scope = "analytics"

    def post(self, request):
        m = request.active_membership
        tid, d = m.tenant_id, request.data
        grade, stream = d.get("grade"), d.get("stream")
        _class_exists(tid, grade, stream)
        learners = list(LearnerProfile.objects.filter(tenant_id=tid, grade=grade, stream=stream).order_by("full_name", "admission_number")[:BULK_MAX + 1])
        if len(learners) > BULK_MAX:
            raise ValidationError({"stream": f"A class can have at most {BULK_MAX} learners here."})
        code = re.sub(r"[^a-z0-9]", "", m.tenant.knec_code.lower())[:12]
        learner_rows, parent_rows, skipped = [], [], []

        for l in learners:
            if LearnerLink.objects.filter(learner=l).exists():
                continue
            adm = l.admission_number.lower()
            username = _free_username(adm, f"{code}.{adm}")
            if username is None:
                skipped.append({"who": l.full_name, "reason": "No free username could be made from the admission number. Create this login by hand."})
                continue
            first, last = _split(l.full_name)
            pw = temp_password()
            try:
                with transaction.atomic():
                    user = User.objects.create_user(username=username, password=pw, first_name=first, last_name=last)
                    TenantMembership.objects.create(user=user, tenant_id=tid, role=R.LEARNER)
                    LearnerLink.objects.create(tenant_id=tid, user=user, learner=l)
                    PasswordFlag.objects.update_or_create(user=user, defaults={"must_change": True})
            except IntegrityError:
                skipped.append({"who": l.full_name, "reason": "The username was taken a moment ago. Try again."})
                continue
            learner_rows.append({"name": l.full_name, "admission_number": l.admission_number, "grade": l.grade, "stream": l.stream,
                                 "username": username, "temporary_password": pw})

        linked_existing = 0
        if d.get("include_parents") is True:
            by_phone = {}
            for l in learners:
                digits = normalize_phone(l.guardian_phone or "")
                if not PHONE_OK.match(digits):
                    skipped.append({"who": f"Guardian of {l.full_name}", "reason": "No valid guardian phone number on file, so no parent login was made."})
                    continue
                by_phone.setdefault(digits[-9:], []).append(l)
            for key, kids in by_phone.items():
                username = f"{code}.p{key}"
                guardian = kids[0].guardian_name or "Parent"
                user = User.objects.filter(username__iexact=username).first()
                pw = None
                if user is not None:
                    if not TenantMembership.objects.filter(user=user, tenant_id=tid, role=R.PARENT).exists():
                        skipped.append({"who": guardian, "reason": f"The username {username} belongs to someone else."})
                        continue
                    new_links = 0
                    for k in kids:
                        _l, made = ParentLink.objects.get_or_create(tenant_id=tid, user=user, learner=k, defaults={"relationship": "Guardian"})
                        new_links += 1 if made else 0
                    linked_existing += 1 if new_links else 0
                    continue
                first, last = _split(guardian)
                pw = temp_password()
                try:
                    with transaction.atomic():
                        user = User.objects.create_user(username=username, password=pw, first_name=first, last_name=last)
                        TenantMembership.objects.create(user=user, tenant_id=tid, role=R.PARENT)
                        PasswordFlag.objects.update_or_create(user=user, defaults={"must_change": True})
                        for k in kids:
                            ParentLink.objects.create(tenant_id=tid, user=user, learner=k, relationship="Guardian")
                except IntegrityError:
                    skipped.append({"who": guardian, "reason": "The username was taken a moment ago. Try again."})
                    continue
                parent_rows.append({"name": guardian, "username": username, "temporary_password": pw, "children": [k.full_name for k in kids]})

        log_event(action="BULK_LOGINS_CREATED", object_type="Class", object_id=f"{grade}/{stream}", request=request, tenant_id=tid,
                  metadata={"learners": len(learner_rows), "parents": len(parent_rows), "skipped": len(skipped)})
        made = bool(learner_rows or parent_rows)
        return Response({"learners": learner_rows, "parents": parent_rows, "skipped": skipped, "linked_existing_parents": linked_existing,
                         "grade": grade, "stream": stream}, status=201 if made else 200)