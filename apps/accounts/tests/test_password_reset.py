"""Forgot-password flow: request a code, then confirm with email + code.

Both endpoints are AllowAny -- a user who forgot their password cannot
authenticate. CELERY_TASK_ALWAYS_EAGER runs the email task inline, so the
code lands in django.core.mail.outbox (same setup as test_verification.py).
"""
import re

from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from apps.accounts.models import User

EMAIL = "patient@example.com"
OLD_PASSWORD = "oldsecret1"
NEW_PASSWORD = "newsecret1"


@override_settings(CELERY_TASK_ALWAYS_EAGER=True, CELERY_TASK_EAGER_PROPAGATES=True)
class PasswordResetTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email=EMAIL,
            phone_number="+998901234567",
            password=OLD_PASSWORD,
            full_name="Patient Zero",
            is_active=True,
        )
        self.client = APIClient()  # deliberately unauthenticated

    def request_reset(self, email=EMAIL, password=NEW_PASSWORD):
        # on_commit callbacks never fire inside TestCase's transaction; run them.
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(
                reverse("password-reset"),
                {"email": email, "password": password},
                format="json",
            )

    def confirm(self, email=EMAIL, code="000000"):
        return self.client.post(
            reverse("password-reset-confirm"),
            {"email": email, "code": code},
            format="json",
        )

    @staticmethod
    def code_from_outbox():
        return re.search(r"\b(\d{6})\b", mail.outbox[-1].body).group(1)

    # ----- request -----

    def test_request_sends_code_and_hashes_pending_password(self):
        response = self.request_reset()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(mail.outbox[-1].to, [EMAIL])
        otp = self.user.otps.get()
        self.assertEqual(otp.purpose, otp.PURPOSE.PASSWORD_RESET)
        # the pending password must not be stored in plaintext
        self.assertNotEqual(otp.new_password, NEW_PASSWORD)
        self.assertTrue(otp.new_password.startswith("pbkdf2_"))

    def test_request_with_unknown_email_is_rejected(self):
        response = self.request_reset(email="ghost@example.com")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(len(mail.outbox), 0)

    # ----- confirm -----

    def test_confirm_without_email_reports_missing_field(self):
        # regression: email used to be read from raw request.data, so omitting
        # it produced a misleading "User with this email does not exist."
        response = self.client.post(
            reverse("password-reset-confirm"), {"code": "123456"}, format="json"
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(str(response.json()["email"][0]), "This field is required.")

    def test_confirm_with_correct_code_changes_password(self):
        self.request_reset()

        response = self.confirm(code=self.code_from_outbox())

        self.assertEqual(response.status_code, 200)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(NEW_PASSWORD))
        self.assertTrue(self.user.otps.get().is_used)
        # and the new password actually works at login
        token = self.client.post(
            reverse("token-obtain"), {"email": EMAIL, "password": NEW_PASSWORD}, format="json"
        )
        self.assertEqual(token.status_code, 200)

    def test_confirm_with_wrong_code_spends_an_attempt(self):
        self.request_reset()
        code = self.code_from_outbox()
        wrong = "000000" if code != "000000" else "111111"

        self.assertEqual(self.confirm(code=wrong).status_code, 400)
        self.assertEqual(self.user.otps.get().attempts, 4)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(OLD_PASSWORD))

    def test_confirm_without_active_code_is_rejected(self):
        self.assertEqual(self.confirm(code="123456").status_code, 400)

    def test_new_request_retires_previous_code(self):
        self.request_reset()
        first_code = self.code_from_outbox()
        self.request_reset(password="othersecret1")

        response = self.confirm(code=first_code)

        if first_code != self.code_from_outbox():
            self.assertEqual(response.status_code, 400)
