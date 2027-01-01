from datetime import date
from decimal import Decimal

from django.test import SimpleTestCase, TestCase, override_settings

from core.models import AuditEvent, ProjectMember, User
from core.tests.helpers import FAST_HASHERS, make_new_project, make_org, make_project, make_user
from datachecks import checks
from datachecks.checks import DataError, parse_csv, run_check
from datachecks.services import run_check_for_project

PAY = "vendor,invoice_no,amount,paid_on,approved_on\n"
PAY_COLS = ("vendor", "invoice_no", "amount", "paid_on")


class ParseTests(SimpleTestCase):
    def test_a_missing_column_is_refused(self):
        with self.assertRaises(DataError):
            parse_csv("vendor,amount\nAcme,1\n", ("vendor", "invoice_no"))

    def test_rows_keep_their_file_line_number(self):
        rows = parse_csv("vendor\nAcme\nZeta\n", ("vendor",))
        self.assertEqual([r["_row"] for r in rows], [2, 3])

    def test_a_file_that_is_not_utf8_is_refused(self):
        with self.assertRaises(DataError):
            parse_csv(b"\xff\xfe\x00bad", ())

    def test_an_empty_file_is_refused(self):
        with self.assertRaises(DataError):
            parse_csv("", ())


class DuplicatePaymentTests(SimpleTestCase):
    def test_the_same_invoice_paid_twice_is_flagged(self):
        rows = parse_csv(PAY + "Acme,INV-1,100,2026-01-05,2026-01-03\n"
                               "Acme,INV-1,250,2026-03-01,2026-01-03\n", PAY_COLS)
        self.assertEqual([f.row for f in checks.duplicate_payments(rows)], [3])

    def test_the_same_amount_within_seven_days_is_flagged(self):
        rows = parse_csv(PAY + "Acme,INV-1,500,2026-01-05,2026-01-03\n"
                               "Acme,INV-2,500,2026-01-09,2026-01-03\n", PAY_COLS)
        self.assertEqual([f.row for f in checks.duplicate_payments(rows)], [3])

    def test_the_same_amount_after_seven_days_is_not_flagged(self):
        rows = parse_csv(PAY + "Acme,INV-1,500,2026-01-05,2026-01-03\n"
                               "Acme,INV-2,500,2026-01-20,2026-01-03\n", PAY_COLS)
        self.assertEqual(checks.duplicate_payments(rows), [])

    def test_the_same_amount_to_different_vendors_is_not_flagged(self):
        rows = parse_csv(PAY + "Acme,INV-1,500,2026-01-05,2026-01-03\n"
                               "Zeta,INV-2,500,2026-01-06,2026-01-03\n", PAY_COLS)
        self.assertEqual(checks.duplicate_payments(rows), [])


class OtherCheckTests(SimpleTestCase):
    def test_a_payment_to_an_unknown_vendor_is_flagged(self):
        payments = parse_csv(PAY + "Acme,INV-1,1,2026-01-05,2026-01-03\n"
                                   "Zeta,INV-2,1,2026-01-06,2026-01-03\n", PAY_COLS)
        vendors = parse_csv("vendor\nAcme\n", ("vendor",))
        self.assertEqual([f.row for f in checks.unknown_vendor(payments, vendors)], [3])

    def test_the_same_person_entering_and_approving_is_flagged(self):
        rows = parse_csv("invoice_no,entered_by,approved_by\n"
                         "INV-1,Dana,Dana\nINV-2,Dana,Marcus\n",
                         ("invoice_no", "entered_by", "approved_by"))
        self.assertEqual([f.row for f in checks.same_person(rows)], [2])

    def test_payment_before_approval_is_flagged_and_same_day_is_not(self):
        rows = parse_csv(PAY + "Acme,INV-1,1,2026-01-02,2026-01-05\n"
                               "Acme,INV-2,1,2026-01-05,2026-01-05\n", PAY_COLS + ("approved_on",))
        self.assertEqual([f.row for f in checks.paid_before_approved(rows)], [2])


class SplitPurchaseTests(SimpleTestCase):
    COLS = ("vendor", "order_date", "amount")
    LIMIT = Decimal("1000")

    def orders(self, *lines):
        return parse_csv("vendor,order_date,amount\n" + "".join(lines), self.COLS)

    def test_two_orders_under_the_limit_that_add_up_past_it_are_flagged(self):
        rows = self.orders("Acme,2026-02-01,600\n", "Acme,2026-02-01,600\n")
        self.assertEqual([f.row for f in checks.split_purchases(rows, self.LIMIT)], [2, 3])

    def test_orders_that_stay_under_the_limit_together_are_not_flagged(self):
        rows = self.orders("Acme,2026-02-01,600\n", "Acme,2026-02-01,300\n")
        self.assertEqual(checks.split_purchases(rows, self.LIMIT), [])

    def test_an_order_over_the_limit_on_its_own_is_not_a_split(self):
        rows = self.orders("Acme,2026-02-01,1500\n", "Acme,2026-02-01,100\n")
        self.assertEqual(checks.split_purchases(rows, self.LIMIT), [])

    def test_orders_on_different_days_are_not_flagged(self):
        rows = self.orders("Acme,2026-02-01,600\n", "Acme,2026-02-02,600\n")
        self.assertEqual(checks.split_purchases(rows, self.LIMIT), [])


class LeaverTests(SimpleTestCase):
    def test_an_active_account_after_leaving_is_flagged(self):
        leavers = parse_csv("user,left_on\nSam,2026-01-10\n", ("user", "left_on"))
        access = parse_csv("user,active\nSam,yes\n", ("user", "active"))
        flags = checks.leavers_with_access(leavers, access, date(2026, 6, 30))
        self.assertEqual([f.row for f in flags], [2])

    def test_an_inactive_account_is_not_flagged(self):
        leavers = parse_csv("user,left_on\nSam,2026-01-10\n", ("user", "left_on"))
        access = parse_csv("user,active\nSam,no\n", ("user", "active"))
        self.assertEqual(checks.leavers_with_access(leavers, access, date(2026, 6, 30)), [])

    def test_someone_who_leaves_after_the_as_of_date_is_not_flagged(self):
        leavers = parse_csv("user,left_on\nSam,2026-12-31\n", ("user", "left_on"))
        access = parse_csv("user,active\nSam,yes\n", ("user", "active"))
        self.assertEqual(checks.leavers_with_access(leavers, access, date(2026, 6, 30)), [])


class RunCheckTests(SimpleTestCase):
    def test_an_unknown_check_is_refused(self):
        with self.assertRaises(DataError):
            run_check("no_such_check", {})

    def test_a_missing_file_is_refused(self):
        with self.assertRaises(DataError):
            run_check("duplicate_payments", {})

    def test_the_split_check_needs_an_approval_limit(self):
        files = {"orders": parse_csv("vendor,order_date,amount\n", ("vendor", "order_date", "amount"))}
        with self.assertRaises(DataError):
            run_check("split_purchases", files)

    def test_the_leaver_check_needs_an_as_of_date(self):
        files = {"leavers": parse_csv("user,left_on\n", ("user", "left_on")),
                 "access": parse_csv("user,active\n", ("user", "active"))}
        with self.assertRaises(DataError):
            run_check("leavers_with_access", files)


@override_settings(PASSWORD_HASHERS=FAST_HASHERS)
class DataCheckServiceTests(TestCase):
    def setUp(self):
        self.org = make_org("kestrel")
        self.blue = make_org("blue-heron")
        self.auditor = make_user(self.org, "priya@kestrel.example", User.Role.AUDITOR)
        self.outsider = make_user(self.org, "raj@kestrel.example", User.Role.AUDITOR)
        self.blue_admin = make_user(self.blue, "admin@blue.example", User.Role.ADMIN)
        self.project = make_project(self.org)
        ProjectMember.objects.create(organization=self.org, project=self.project,
                                     user=self.auditor, role="AUDITOR")
        self.uploads = {"payments": (PAY + "Acme,INV-1,500,2026-01-05,2026-01-03\n"
                                           "Acme,INV-2,500,2026-01-06,2026-01-03\n").encode()}

    def test_a_member_runs_the_check_and_gets_the_flags(self):
        flags = run_check_for_project(self.auditor, project_pk=self.project.pk,
                                      check_key="duplicate_payments", uploads=self.uploads)
        self.assertEqual([f.row for f in flags], [3])

    def test_the_run_is_audited_with_counts_only(self):
        run_check_for_project(self.auditor, project_pk=self.project.pk,
                              check_key="duplicate_payments", uploads=self.uploads)
        event = AuditEvent.objects.get(action="datacheck.run")
        self.assertEqual(event.details["flags"], 1)
        self.assertNotIn("Acme", str(event.details))

    def test_a_non_member_gets_404(self):
        from django.http import Http404
        with self.assertRaises(Http404):
            run_check_for_project(self.outsider, project_pk=self.project.pk,
                                  check_key="duplicate_payments", uploads=self.uploads)

    def test_another_organization_gets_404(self):
        from django.http import Http404
        with self.assertRaises(Http404):
            run_check_for_project(self.blue_admin, project_pk=self.project.pk,
                                  check_key="duplicate_payments", uploads=self.uploads)
