from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch

from django.contrib.admin.sites import AdminSite
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.http import HttpResponse
from django.test import RequestFactory, TestCase
from django.urls import NoReverseMatch, reverse

from accounts.models import UserRole
from audit.models import AuditLog

from .admin import ExpenseAdmin
from .models import Expense
from .selectors import get_expense_by_id, get_expenses
from .services import archive_expense, create_expense, update_expense

User = get_user_model()


class ExpenseModelTests(TestCase):

    def setUp(self):
        self.owner = User.objects.create_user(
            email="expense-owner@example.com",
            password="TestPass123!",
            role=UserRole.STORE_OWNER,
        )
        self.customer = User.objects.create_user(
            email="expense-customer@example.com",
            password="TestPass123!",
            role=UserRole.CUSTOMER,
        )

    def _create(self, **overrides):
        values = {
            "category": "إيجار",
            "description": "إيجار المحل",
            "amount": Decimal("500.00"),
            "expense_date": date(2026, 1, 15),
            "created_by": self.owner,
        }
        values.update(overrides)
        return Expense.objects.create(**values)

    def test_create_valid_expense(self):
        expense = self._create()

        self.assertEqual(expense.category, "إيجار")
        self.assertEqual(expense.amount, Decimal("500.00"))
        self.assertEqual(expense.expense_date, date(2026, 1, 15))
        self.assertEqual(expense.created_by, self.owner)
        self.assertFalse(expense.is_archived)

    def test_zero_amount_rejected(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self._create(amount=Decimal("0.00"))

    def test_negative_amount_rejected(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self._create(amount=Decimal("-1.00"))

    def test_amount_keeps_two_decimals(self):
        expense = self._create(amount=Decimal("10.5"))

        self.assertEqual(expense.amount, Decimal("10.50"))

    def test_default_is_not_archived(self):
        expense = self._create()

        self.assertFalse(expense.is_archived)

    def test_created_by_is_protected(self):
        self._create()

        with self.assertRaises(ProtectedError):
            self.owner.delete()

        self.assertTrue(Expense.objects.filter(created_by=self.owner).exists())
        self.assertTrue(User.objects.filter(pk=self.owner.pk).exists())


class ExpenseDecimalPrecisionTests(TestCase):

    def setUp(self):
        self.owner = User.objects.create_user(
            email="expense-dec-owner@example.com",
            password="TestPass123!",
            role=UserRole.STORE_OWNER,
        )

    def _build(self, amount):
        return Expense(
            category="مستلزمات",
            description="مستلزمات نظافة",
            amount=amount,
            expense_date=date(2026, 1, 1),
            created_by=self.owner,
        )

    def test_full_clean_rejects_three_decimals(self):
        expense = self._build(Decimal("10.505"))

        with self.assertRaises(ValidationError):
            expense.full_clean()

    def test_full_clean_accepts_two_decimals(self):
        expense = self._build(Decimal("10.50"))

        expense.full_clean()

        self.assertEqual(expense.amount, Decimal("10.50"))


class ExpenseAdminPermissionTests(TestCase):

    def setUp(self):
        self.owner = User.objects.create_user(
            email="expense-admin-owner@example.com",
            password="TestPass123!",
            role=UserRole.STORE_OWNER,
        )
        self.staff = User.objects.create_user(
            email="expense-admin-staff@example.com",
            password="TestPass123!",
            role=UserRole.STAFF,
        )
        self.customer = User.objects.create_user(
            email="expense-admin-customer@example.com",
            password="TestPass123!",
            role=UserRole.CUSTOMER,
        )
        self.superuser = User.objects.create_user(
            email="expense-admin-super@example.com",
            password="TestPass123!",
            role=UserRole.CUSTOMER,
        )
        self.superuser.is_staff = True
        self.superuser.is_superuser = True
        self.superuser.save()

        self.admin = ExpenseAdmin(Expense, AdminSite())
        self.factory = RequestFactory()

    def _request(self, user):
        request = self.factory.get("/")
        request.user = user
        return request

    def test_owner_can_add_change_view(self):
        request = self._request(self.owner)

        self.assertTrue(self.admin.has_module_permission(request))
        self.assertTrue(self.admin.has_view_permission(request))
        self.assertTrue(self.admin.has_add_permission(request))
        self.assertTrue(self.admin.has_change_permission(request))

    def test_non_owner_is_denied(self):
        for user in (self.staff, self.customer, self.superuser):
            with self.subTest(role=user.role, superuser=user.is_superuser):
                request = self._request(user)
                self.assertFalse(self.admin.has_module_permission(request))
                self.assertFalse(self.admin.has_view_permission(request))
                self.assertFalse(self.admin.has_add_permission(request))
                self.assertFalse(self.admin.has_change_permission(request))

    def test_delete_is_always_denied(self):
        request = self._request(self.owner)

        self.assertFalse(self.admin.has_delete_permission(request))
        self.assertFalse(
            self.admin.has_delete_permission(request, obj=None)
        )


class ExpenseServicesTests(TestCase):

    def setUp(self):
        self.owner = User.objects.create_user(
            email="exp-svc-owner@example.com",
            password="TestPass123!",
            role=UserRole.STORE_OWNER,
        )
        self.staff = User.objects.create_user(
            email="exp-svc-staff@example.com",
            password="TestPass123!",
            role=UserRole.STAFF,
        )
        self.customer = User.objects.create_user(
            email="exp-svc-customer@example.com",
            password="TestPass123!",
            role=UserRole.CUSTOMER,
        )

    def _create(self, **overrides):
        values = {
            "actor": self.owner,
            "category": "إيجار",
            "description": "إيجار المحل",
            "amount": Decimal("500.00"),
            "expense_date": date(2026, 1, 15),
        }
        values.update(overrides)
        return create_expense(**values)

    def test_create_requires_owner(self):
        for actor in (self.staff, self.customer):
            with self.subTest(role=actor.role):
                with self.assertRaises(PermissionDenied):
                    self._create(actor=actor)
        self.assertEqual(Expense.objects.count(), 0)

    def test_create_success_and_audit(self):
        expense = self._create()

        self.assertEqual(expense.created_by, self.owner)
        self.assertFalse(expense.is_archived)

        logs = AuditLog.objects.filter(
            entity="expenses.Expense",
            entity_id=str(expense.pk),
        )
        self.assertEqual(logs.count(), 1)
        log = logs.get()
        self.assertEqual(log.action, AuditLog.Action.CREATE)
        self.assertEqual(log.actor, self.owner)
        self.assertNotIn("amount", log.summary.lower())
        self.assertNotIn(str(expense.amount), log.summary)

    def test_create_rejects_invalid_amounts(self):
        for amount in (
            Decimal("0.00"),
            Decimal("-1.00"),
            Decimal("10.505"),
        ):
            with self.subTest(amount=amount):
                with self.assertRaises(ValidationError):
                    self._create(amount=amount)
        self.assertEqual(Expense.objects.count(), 0)

    def test_update_requires_owner(self):
        expense = self._create()

        with self.assertRaises(PermissionDenied):
            update_expense(
                actor=self.customer,
                expense_id=expense.pk,
                category="آخر",
            )

    def test_update_success_and_audit(self):
        expense = self._create()

        updated = update_expense(
            actor=self.owner,
            expense_id=expense.pk,
            category="كهرباء",
            amount=Decimal("250.50"),
        )

        self.assertEqual(updated.category, "كهرباء")
        self.assertEqual(updated.amount, Decimal("250.50"))

        logs = AuditLog.objects.filter(
            entity="expenses.Expense",
            entity_id=str(expense.pk),
            action=AuditLog.Action.UPDATE,
        )
        self.assertEqual(logs.count(), 1)
        self.assertNotIn(str(updated.amount), logs.get().summary)

    def test_update_rejects_protected_fields(self):
        expense = self._create()

        with self.assertRaises(ValidationError):
            update_expense(
                actor=self.owner,
                expense_id=expense.pk,
                created_by=self.staff,
            )

        with self.assertRaises(ValidationError):
            update_expense(
                actor=self.owner,
                expense_id=expense.pk,
                is_archived=True,
            )

    def test_update_archived_rejected(self):
        expense = self._create()
        archive_expense(actor=self.owner, expense_id=expense.pk)

        with self.assertRaises(ValidationError):
            update_expense(
                actor=self.owner,
                expense_id=expense.pk,
                category="آخر",
            )

    def test_archive_requires_owner(self):
        expense = self._create()

        with self.assertRaises(PermissionDenied):
            archive_expense(actor=self.staff, expense_id=expense.pk)

        expense.refresh_from_db()
        self.assertFalse(expense.is_archived)

    def test_archive_success_and_idempotent(self):
        expense = self._create()

        archived = archive_expense(actor=self.owner, expense_id=expense.pk)
        self.assertTrue(archived.is_archived)

        status_logs = AuditLog.objects.filter(
            entity="expenses.Expense",
            entity_id=str(expense.pk),
            action=AuditLog.Action.STATUS_CHANGE,
        )
        self.assertEqual(status_logs.count(), 1)

        again = archive_expense(actor=self.owner, expense_id=expense.pk)
        self.assertTrue(again.is_archived)
        self.assertEqual(
            AuditLog.objects.filter(
                entity="expenses.Expense",
                entity_id=str(expense.pk),
            ).count(),
            2,
        )

    def test_audit_failure_rolls_back_create(self):
        with patch(
            "audit.models.AuditLog.objects.create",
            side_effect=RuntimeError("AUDIT_FAILURE"),
        ):
            with self.assertRaises(RuntimeError):
                self._create()

        self.assertEqual(Expense.objects.count(), 0)
        self.assertEqual(AuditLog.objects.count(), 0)

    def test_audit_failure_rolls_back_update(self):
        expense = self._create()
        before = AuditLog.objects.count()

        with patch(
            "audit.models.AuditLog.objects.create",
            side_effect=RuntimeError("AUDIT_FAILURE"),
        ):
            with self.assertRaises(RuntimeError):
                update_expense(
                    actor=self.owner,
                    expense_id=expense.pk,
                    category="آخر",
                )

        expense.refresh_from_db()
        self.assertEqual(expense.category, "إيجار")
        self.assertEqual(AuditLog.objects.count(), before)

    def test_audit_failure_rolls_back_archive(self):
        expense = self._create()
        before = AuditLog.objects.count()

        with patch(
            "audit.models.AuditLog.objects.create",
            side_effect=RuntimeError("AUDIT_FAILURE"),
        ):
            with self.assertRaises(RuntimeError):
                archive_expense(actor=self.owner, expense_id=expense.pk)

        expense.refresh_from_db()
        self.assertFalse(expense.is_archived)
        self.assertEqual(AuditLog.objects.count(), before)


    def test_create_rejects_amount_over_max_digits(self):
        with self.assertRaises(ValidationError):
            self._create(amount=Decimal("12345678901.00"))

    def test_create_accepts_amount_at_max_digits(self):
        expense = self._create(amount=Decimal("9999999999.99"))

        self.assertEqual(expense.amount, Decimal("9999999999.99"))

    def test_staff_and_customer_rejected_for_all_services(self):
        expense = self._create()

        for actor in (self.staff, self.customer):
            with self.subTest(role=actor.role):
                with self.assertRaises(PermissionDenied):
                    create_expense(
                        actor=actor,
                        category="x",
                        description="x",
                        amount=Decimal("1.00"),
                        expense_date=date(2026, 1, 1),
                    )
                with self.assertRaises(PermissionDenied):
                    update_expense(
                        actor=actor,
                        expense_id=expense.pk,
                        category="y",
                    )
                with self.assertRaises(PermissionDenied):
                    archive_expense(
                        actor=actor,
                        expense_id=expense.pk,
                    )

        expense.refresh_from_db()
        self.assertFalse(expense.is_archived)
        self.assertEqual(expense.category, "إيجار")


class ExpenseSelectorsTests(TestCase):

    def setUp(self):
        self.owner = User.objects.create_user(
            email="exp-sel-owner@example.com",
            password="TestPass123!",
            role=UserRole.STORE_OWNER,
        )

    def _bulk(self, count, *, start_day=1):
        base = date(2026, 1, start_day)
        return Expense.objects.bulk_create([
            Expense(
                category="مصروف",
                description="وصف",
                amount=Decimal("10.00"),
                expense_date=base + timedelta(days=index),
                created_by=self.owner,
            )
            for index in range(count)
        ])

    def test_excludes_archived_by_default(self):
        first = self._create_one()
        second = self._create_one()
        archive_expense(actor=self.owner, expense_id=second.pk)

        results = get_expenses()
        self.assertEqual([e.pk for e in results], [first.pk])

    def _create_one(self):
        return create_expense(
            actor=self.owner,
            category="إيجار",
            description="إيجار",
            amount=Decimal("100.00"),
            expense_date=date(2026, 1, 1),
        )

    def test_include_archived(self):
        first = self._create_one()
        second = self._create_one()
        archive_expense(actor=self.owner, expense_id=second.pk)

        results = get_expenses(include_archived=True)
        self.assertEqual(len(results), 2)

    def test_cap_at_50(self):
        self._bulk(60)

        self.assertEqual(len(get_expenses(limit=100)), 50)
        self.assertEqual(len(get_expenses()), 50)

    def test_ordering(self):
        a = self._create_one()
        Expense.objects.filter(pk=a.pk).update(expense_date=date(2026, 1, 1))
        b = create_expense(
            actor=self.owner,
            category="كهرباء",
            description="كهرباء",
            amount=Decimal("50.00"),
            expense_date=date(2026, 2, 1),
        )

        results = get_expenses()
        self.assertEqual(results[0].pk, b.pk)

    def test_get_by_id_excludes_archived(self):
        expense = self._create_one()
        archive_expense(actor=self.owner, expense_id=expense.pk)

        self.assertIsNone(get_expense_by_id(expense_id=expense.pk))
        self.assertIsNotNone(
            get_expense_by_id(
                expense_id=expense.pk,
                include_archived=True,
            )
        )


class ExpenseViewsTests(TestCase):

    def setUp(self):
        self.owner = User.objects.create_user(
            email="exp-view-owner@example.com",
            password="TestPass123!",
            role=UserRole.STORE_OWNER,
        )
        self.staff = User.objects.create_user(
            email="exp-view-staff@example.com",
            password="TestPass123!",
            role=UserRole.STAFF,
        )
        self.customer = User.objects.create_user(
            email="exp-view-customer@example.com",
            password="TestPass123!",
            role=UserRole.CUSTOMER,
        )

    def _create(self, **overrides):
        values = {
            "actor": self.owner,
            "category": "إيجار",
            "description": "إيجار المحل",
            "amount": Decimal("500.00"),
            "expense_date": date(2026, 1, 15),
        }
        values.update(overrides)
        return create_expense(**values)

    def test_list_requires_login(self):
        response = self.client.get(reverse("expenses:list"))
        self.assertEqual(response.status_code, 302)
        self.assertIn("/accounts/login/", response.url)

    def test_list_staff_and_customer_forbidden(self):
        for user in (self.staff, self.customer):
            with self.subTest(role=user.role):
                self.client.force_login(user)
                response = self.client.get(reverse("expenses:list"))
                self.assertEqual(response.status_code, 403)

    def test_owner_list_ok(self):
        self._create()
        self.client.force_login(self.owner)

        with patch("expenses.views.render") as mock_render:
            mock_render.return_value = HttpResponse("ok")
            response = self.client.get(reverse("expenses:list"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            len(mock_render.call_args.args[2]["expenses"]),
            1,
        )

    def test_detail_requires_login(self):
        expense = self._create()
        response = self.client.get(
            reverse("expenses:detail", kwargs={"expense_id": expense.pk})
        )
        self.assertEqual(response.status_code, 302)

    def test_detail_staff_forbidden(self):
        expense = self._create()
        self.client.force_login(self.staff)
        response = self.client.get(
            reverse("expenses:detail", kwargs={"expense_id": expense.pk})
        )
        self.assertEqual(response.status_code, 403)

    def test_owner_detail_ok(self):
        expense = self._create()
        self.client.force_login(self.owner)

        with patch("expenses.views.render") as mock_render:
            mock_render.return_value = HttpResponse("ok")
            response = self.client.get(
                reverse(
                    "expenses:detail",
                    kwargs={"expense_id": expense.pk},
                )
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            mock_render.call_args.args[2]["expense"].pk,
            expense.pk,
        )

    def test_archived_detail_is_404(self):
        expense = self._create()
        archive_expense(actor=self.owner, expense_id=expense.pk)

        self.client.force_login(self.owner)
        response = self.client.get(
            reverse("expenses:detail", kwargs={"expense_id": expense.pk})
        )
        self.assertEqual(response.status_code, 404)

    def test_create_requires_login(self):
        response = self.client.get(reverse("expenses:create"))
        self.assertEqual(response.status_code, 302)

    def test_create_staff_forbidden(self):
        self.client.force_login(self.staff)
        response = self.client.get(reverse("expenses:create"))
        self.assertEqual(response.status_code, 403)

    def test_owner_create_success(self):
        self.client.force_login(self.owner)
        response = self.client.post(
            reverse("expenses:create"),
            {
                "category": "كهرباء",
                "description": "فاتورة كهرباء",
                "amount": "250.50",
                "expense_date": "2026-02-01",
                "notes": "ملاحظة",
            },
        )

        expense = Expense.objects.get()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            response.url,
            reverse(
                "expenses:detail",
                kwargs={"expense_id": expense.pk},
            ),
        )
        self.assertEqual(expense.amount, Decimal("250.50"))
        self.assertEqual(expense.created_by, self.owner)

    def test_create_invalid_amount_no_change(self):
        self.client.force_login(self.owner)
        response = self.client.post(
            reverse("expenses:create"),
            {
                "category": "x",
                "description": "x",
                "amount": "abc",
                "expense_date": "2026-02-01",
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(Expense.objects.count(), 0)

    def test_update_requires_login(self):
        expense = self._create()
        response = self.client.get(
            reverse(
                "expenses:update",
                kwargs={"expense_id": expense.pk},
            )
        )
        self.assertEqual(response.status_code, 302)

    def test_update_staff_forbidden(self):
        expense = self._create()
        self.client.force_login(self.staff)
        response = self.client.get(
            reverse(
                "expenses:update",
                kwargs={"expense_id": expense.pk},
            )
        )
        self.assertEqual(response.status_code, 403)

    def test_owner_update_success(self):
        expense = self._create()
        self.client.force_login(self.owner)
        response = self.client.post(
            reverse(
                "expenses:update",
                kwargs={"expense_id": expense.pk},
            ),
            {"category": "ماء"},
        )

        expense.refresh_from_db()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(expense.category, "ماء")

    def test_update_archived_is_404(self):
        expense = self._create()
        archive_expense(actor=self.owner, expense_id=expense.pk)

        self.client.force_login(self.owner)
        response = self.client.post(
            reverse(
                "expenses:update",
                kwargs={"expense_id": expense.pk},
            ),
            {"category": "آخر"},
        )

        self.assertEqual(response.status_code, 404)
        expense.refresh_from_db()
        self.assertEqual(expense.category, "إيجار")

    def test_archive_requires_login(self):
        expense = self._create()
        response = self.client.post(
            reverse(
                "expenses:archive",
                kwargs={"expense_id": expense.pk},
            )
        )
        self.assertEqual(response.status_code, 302)

    def test_archive_staff_forbidden(self):
        expense = self._create()
        self.client.force_login(self.staff)
        response = self.client.post(
            reverse(
                "expenses:archive",
                kwargs={"expense_id": expense.pk},
            )
        )
        self.assertEqual(response.status_code, 403)

    def test_owner_archive_success(self):
        expense = self._create()
        self.client.force_login(self.owner)
        response = self.client.post(
            reverse(
                "expenses:archive",
                kwargs={"expense_id": expense.pk},
            )
        )

        expense.refresh_from_db()
        self.assertEqual(response.status_code, 302)
        self.assertTrue(expense.is_archived)

    def test_archive_already_archived_is_404(self):
        expense = self._create()
        archive_expense(actor=self.owner, expense_id=expense.pk)

        self.client.force_login(self.owner)
        response = self.client.post(
            reverse(
                "expenses:archive",
                kwargs={"expense_id": expense.pk},
            )
        )
        self.assertEqual(response.status_code, 404)

    def test_get_on_archive_not_allowed(self):
        expense = self._create()
        self.client.force_login(self.owner)
        response = self.client.get(
            reverse(
                "expenses:archive",
                kwargs={"expense_id": expense.pk},
            )
        )

        self.assertEqual(response.status_code, 405)
        expense.refresh_from_db()
        self.assertFalse(expense.is_archived)

    def test_customer_forbidden_for_all_views(self):
        expense = self._create()
        self.client.force_login(self.customer)

        cases = [
            ("get", reverse(
                "expenses:detail",
                kwargs={"expense_id": expense.pk},
            )),
            ("get", reverse("expenses:create")),
            ("get", reverse(
                "expenses:update",
                kwargs={"expense_id": expense.pk},
            )),
            ("post", reverse(
                "expenses:archive",
                kwargs={"expense_id": expense.pk},
            )),
        ]

        for method, url in cases:
            with self.subTest(url=url):
                response = getattr(self.client, method)(url)
                self.assertEqual(response.status_code, 403)

    def test_no_delete_route(self):
        with self.assertRaises(NoReverseMatch):
            reverse(
                "expenses:delete",
                kwargs={"expense_id": 1},
            )

    def test_view_calls_service_with_actor(self):
        self.client.force_login(self.owner)
        with patch("expenses.views.create_expense") as mock_create:
            mock_create.return_value = Expense(pk=123)
            response = self.client.post(
                reverse("expenses:create"),
                {
                    "category": "إيجار",
                    "description": "إيجار",
                    "amount": "500.00",
                    "expense_date": "2026-01-15",
                },
            )

        self.assertEqual(response.status_code, 302)
        mock_create.assert_called_once()
        _, kwargs = mock_create.call_args
        self.assertEqual(kwargs["actor"], self.owner)
        self.assertEqual(kwargs["amount"], Decimal("500.00"))
        self.assertEqual(kwargs["expense_date"], date(2026, 1, 15))