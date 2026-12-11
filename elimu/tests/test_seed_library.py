import tempfile
from pathlib import Path
from unittest import mock

from django.core.management import call_command
from django.test import TestCase, override_settings

from elimu import admin as elimu_admin
from elimu.management.commands import seed_library
from elimu.models import Resource
from elimu.validators import sniff_document_type

from .base import client_for, make_user


class SeedLibraryTests(TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for mod in (seed_library, elimu_admin):
            p = mock.patch.object(mod, "LIBRARY_ROOT", Path(self.tmp.name).resolve())
            p.start(); self.addCleanup(p.stop)

    def test_seed_adds_valid_samples_that_match_the_shop_filters(self):
        call_command("seed_library", verbosity=0)
        rows = Resource.objects.filter(code__startswith="SAMPLE-")
        self.assertEqual(rows.count(), len(seed_library.SAMPLES))
        for r in rows:
            self.assertIn(r.category, Resource.CATEGORIES)
            self.assertIn(r.grade, Resource.LEVELS)
            self.assertIn(r.subject, Resource.SUBJECTS)
            self.assertTrue(r.level)
            f = Path(self.tmp.name) / r.file_path
            self.assertTrue(f.is_file())
            self.assertIsNotNone(sniff_document_type(f.read_bytes()[:16]))      # a real PDF, so a buyer can download it
        u = make_user("shopper")
        cat = client_for(u).get("/api/v1/store/resources/").json()["results"]
        self.assertEqual(len(cat), len(seed_library.SAMPLES))
        self.assertTrue(all("file_path" not in x for x in cat))

    def test_seed_twice_does_not_duplicate_and_remove_takes_off_sale(self):
        call_command("seed_library", verbosity=0); call_command("seed_library", verbosity=0)
        self.assertEqual(Resource.objects.count(), len(seed_library.SAMPLES))
        call_command("seed_library", "--remove", verbosity=0)
        self.assertFalse(Resource.objects.filter(is_active=True).exists())
        self.assertEqual(len(client_for(make_user("shopper")).get("/api/v1/store/resources/").json()["results"]), 0)
        call_command("seed_library", verbosity=0)
        self.assertEqual(Resource.objects.filter(is_active=True).count(), len(seed_library.SAMPLES))

    def test_admin_form_offers_only_the_shop_names_but_keeps_an_old_value(self):
        form = elimu_admin.ResourceAdminForm()
        self.assertEqual([c[0] for c in form.fields["category"].choices], Resource.CATEGORIES)
        self.assertIn("Grade 10", [c[0] for c in form.fields["grade"].choices])
        old = Resource.objects.create(code="OLD-1", title="t", category="Scheme of work", grade="Grade 8", price_kes=10, file_path="x.pdf")
        form = elimu_admin.ResourceAdminForm(instance=old)
        self.assertIn("Scheme of work", [c[0] for c in form.fields["category"].choices])