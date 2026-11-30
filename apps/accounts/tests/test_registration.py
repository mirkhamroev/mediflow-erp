"""Sign-up flow: register -> (resend) -> verify-email -> login.

No User row may exist until the emailed code is verified; until then the data lives
in PendingRegistration. CELERY_TASK_ALWAYS_EAGER runs the email task inline, so the
code lands in django.core.mail.outbox (same setup as test_password_reset.py).
"""
import re
from datetime import timedelta
from io import StringIO

from django.core import mail
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import PendingRegistration, User

EMAIL = "newpatient@example.com"
PHONE = "+998901234567"
PASSWORD = "secret123"


@override_settings(CELERY_TASK_ALWAYS_EAGER=True, CELERY_TASK_EAGER_PROPAGATES=True)
class RegistrationTests(TestCase):
    def setUp(self):
        self.client = APIClient()

    def register(self, email=EMAIL, phone=PHONE, full_name="New Patient"):
        # on_commit callbacks never fire inside TestCase's transaction; run them.
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(
                reverse("register"),
                {"email": email, "phone_number": phone, "password": PASSWORD, "full_name": full_name},
                format="json",
            )

    def verify(self, code, email=EMAIL):
        return self.client.post(reverse("verify-email"), {"email": email, "code": code}, format="json")

    def resend(self, email=EMAIL):
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(reverse("resend-verification-email"), {"email": email}, format="json")

    def login(self, email=EMAIL, password=PASSWORD):
        return self.client.post(reverse("token-obtain"), {"email": email, "password": password}, format="json")

    @staticmethod
    def code_from_outbox():
        return re.search(r"\b(\d{6})\b", mail.outbox[-1].body).group(1)

    @staticmethod
    def wrong(code):
        return str((int(code) + 1) % 1000000).zfill(6)

    # ----- register -----

    def test_register_stores_pending_signup_but_no_user(self):
        response = self.register()

        self.assertEqual(response.status_code, 201)
        self.assertFalse(User.objects.filter(email=EMAIL).exists())
        pending = PendingRegistration.objects.get(email=EMAIL)
        self.assertTrue(pending.password.startswith("pbkdf2_"))  # never plaintext
        self.assertEqual(mail.outbox[-1].to, [EMAIL])

    def test_unverified_signup_cannot_log_in(self):
        self.register()
        self.assertEqual(self.login().status_code, 401)

    def test_register_with_existing_user_email_or_phone_is_400_not_500(self):
        User.objects.create_user(email=EMAIL, phone_number=PHONE, password=PASSWORD,
                                 full_name="Existing", is_active=True)

        self.assertEqual(self.register().status_code, 400)
        self.assertEqual(self.register(email="other@example.com").status_code, 400)
        self.assertFalse(PendingRegistration.objects.exists())

    def test_registering_again_replaces_pending_and_old_code(self):
        self.register(full_name="Typo Name")
        old_code = self.code_from_outbox()
        self.register(full_name="Right Name")
        new_code = self.code_from_outbox()

        self.assertEqual(PendingRegistration.objects.count(), 1)
        if old_code != new_code:
            self.assertEqual(self.verify(old_code).status_code, 400)
        self.assertEqual(self.verify(new_code).status_code, 201)
        self.assertEqual(User.objects.get(email=EMAIL).full_name, "Right Name")

    # ----- verify -----

    def test_verify_creates_active_user_and_allows_login(self):
        self.register()
        response = self.verify(self.code_from_outbox())

        self.assertEqual(response.status_code, 201)
        user = User.objects.get(email=EMAIL)
        self.assertTrue(user.is_active)
        self.assertTrue(user.check_password(PASSWORD))  # hashed once, not twice
        self.assertFalse(PendingRegistration.objects.exists())
        self.assertEqual(self.login().status_code, 200)

    def test_wrong_code_spends_attempts_then_locks(self):
        self.register()
        code = self.code_from_outbox()
        with self.settings(OTP_MAX_ATTEMPTS=2):
            self.resend()  # re-issue so the 2-attempt budget applies
        code = self.code_from_outbox()

        self.assertIn("1 attempt(s) remaining", str(self.verify(self.wrong(code)).json()))
        self.assertEqual(self.verify(self.wrong(code)).status_code, 400)
        # budget spent: even the right code is refused until a resend
        self.assertEqual(self.verify(code).status_code, 400)
        self.assertFalse(User.objects.filter(email=EMAIL).exists())

    def test_expired_code_is_rejected(self):
        self.register()
        PendingRegistration.objects.update(expires_at=timezone.now() - timedelta(seconds=1))

        self.assertEqual(self.verify(self.code_from_outbox()).status_code, 400)
        self.assertFalse(User.objects.filter(email=EMAIL).exists())

    def test_verify_without_registration_is_rejected(self):
        self.assertEqual(self.verify("123456").status_code, 400)

    def test_verify_when_phone_was_taken_meanwhile_is_400_and_keeps_pending(self):
        self.register()
        code = self.code_from_outbox()
        User.objects.create_user(email="fast@example.com", phone_number=PHONE, password=PASSWORD,
                                 full_name="Faster", is_active=True)

        self.assertEqual(self.verify(code).status_code, 400)
        self.assertTrue(PendingRegistration.objects.filter(email=EMAIL).exists())

    # ----- resend -----

    def test_resend_issues_new_code_and_resets_attempts(self):
        self.register()
        old_code = self.code_from_outbox()
        self.verify(self.wrong(old_code))

        self.assertEqual(self.resend().status_code, 200)
        new_code = self.code_from_outbox()
        pending = PendingRegistration.objects.get(email=EMAIL)
        self.assertEqual(pending.attempts, 5)
        if old_code != new_code:
            self.assertEqual(self.verify(old_code).status_code, 400)
        self.assertEqual(self.verify(new_code).status_code, 201)

    def test_resend_cannot_reactivate_a_deactivated_user(self):
        # regression: resend + verify used to set is_active=True on ANY existing user
        User.objects.create_user(email=EMAIL, phone_number=PHONE, password=PASSWORD,
                                 full_name="Deactivated", is_active=False)

        self.assertEqual(self.resend().status_code, 400)
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(self.verify("123456").status_code, 400)
        self.assertFalse(User.objects.get(email=EMAIL).is_active)

    # ----- purge -----

    def test_purge_command_deletes_only_stale_pending_signups(self):
        self.register()
        self.register(email="fresh@example.com", phone="+998907654321")
        PendingRegistration.objects.filter(email=EMAIL).update(created_at=timezone.now() - timedelta(hours=25))

        call_command("purge_pending_registrations", stdout=StringIO())

        self.assertEqual(list(PendingRegistration.objects.values_list("email", flat=True)), ["fresh@example.com"])
