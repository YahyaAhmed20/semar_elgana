from datetime import date, datetime, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import UserRole
from orders.models import Order, OrderItem, OrderStatusHistory
from orders.services import transition_order_status
from reports.services import profit_report, sales_report
from store_settings.services import get_store_settings

from .models import CommissionPayout, OrderCommission, StoreCommissionRate
from .selectors import commission_summary, get_store_summaries
from .services import accrue_for_order, record_payout, set_store_rate

User = get_user_model()


class CommissionTestCase(TestCase):
    def setUp(self):
        self.developer = User.objects.create_user(
            email="dev@example.com",
            password="TestPass123!",
            role=UserRole.PLATFORM_DEVELOPER,
        )
        self.owner = User.objects.create_user(
            email="owner@example.com",
            password="TestPass123!",
            role=UserRole.STORE_OWNER,
        )
        self.customer = User.objects.create_user(
            email="customer@example.com",
            password="TestPass123!",
            role=UserRole.CUSTOMER,
        )
        self.store = get_store_settings()

    _seq = 0

    def _order(
        self,
        *,
        status,
        subtotal="200.00",
        delivery_fee="50.00",
        with_item=True,
    ):
        CommissionTestCase._seq += 1
        order = Order.objects.create(
            order_number=f"COMM-{CommissionTestCase._seq}",
            customer=self.customer,
            customer_name="عميل",
            recipient_name="مستلم",
            phone="01000000000",
            address_details="عنوان",
            delivery_zone_name="منطقة",
            delivery_fee=Decimal(delivery_fee),
            subtotal=Decimal(subtotal),
            discount_total=Decimal("0.00"),
            grand_total=Decimal(subtotal) + Decimal(delivery_fee),
            status=status,
        )
        if with_item:
            OrderItem.objects.create(
                order=order,
                product_name="منتج",
                option_name="1kg",
                quantity_value="1.000",
                unit="kg",
                quantity=Decimal("1"),
                unit_price=Decimal(subtotal),
                cost_price=Decimal("70.00"),
                line_total=Decimal(subtotal),
            )
        return order

    def _deliver(self, order):
        transition_order_status(
            order_id=order.pk,
            new_status=Order.Status.DELIVERED,
            performed_by=self.owner,
        )
        order.refresh_from_db()
        return order


class CommissionAccrualTests(CommissionTestCase):
    def test_accrues_on_delivery_only(self):
        order = self._order(status=Order.Status.OUT_FOR_DELIVERY)
        self.assertFalse(OrderCommission.objects.filter(order=order).exists())

        self._deliver(order)

        commission = OrderCommission.objects.get(order=order)
        self.assertEqual(commission.rate_percent, Decimal("5.00"))
        self.assertEqual(commission.commission_amount, Decimal("10.00"))

    def test_uses_subtotal_not_grand_total(self):
        order = self._order(
            status=Order.Status.OUT_FOR_DELIVERY,
            subtotal="200.00",
            delivery_fee="50.00",
        )
        self._deliver(order)

        commission = OrderCommission.objects.get(order=order)
        # 5% of subtotal (200) = 10, NOT 5% of grand_total (250) = 12.5
        self.assertEqual(commission.commission_amount, Decimal("10.00"))

    def test_no_commission_for_pending(self):
        order = self._order(status=Order.Status.PENDING)
        self.assertFalse(OrderCommission.objects.filter(order=order).exists())

    def test_no_commission_for_rejected(self):
        order = self._order(status=Order.Status.PENDING)
        transition_order_status(
            order_id=order.pk,
            new_status=Order.Status.REJECTED,
            performed_by=self.owner,
            reason="مرفوض",
        )
        self.assertFalse(OrderCommission.objects.filter(order=order).exists())

    def test_no_commission_for_cancelled(self):
        order = self._order(status=Order.Status.CONFIRMED)
        transition_order_status(
            order_id=order.pk,
            new_status=Order.Status.CANCELLED,
            performed_by=self.owner,
            reason="إلغاء",
        )
        self.assertFalse(OrderCommission.objects.filter(order=order).exists())

    def test_repeated_delivery_does_not_duplicate(self):
        order = self._order(status=Order.Status.OUT_FOR_DELIVERY)
        self._deliver(order)

        with self.assertRaises(ValidationError):
            transition_order_status(
                order_id=order.pk,
                new_status=Order.Status.DELIVERED,
                performed_by=self.owner,
            )

        self.assertEqual(
            OrderCommission.objects.filter(order=order).count(), 1
        )

    def test_accrue_is_idempotent(self):
        order = self._deliver(
            self._order(status=Order.Status.OUT_FOR_DELIVERY)
        )
        accrue_for_order(order=order)
        accrue_for_order(order=order)
        self.assertEqual(
            OrderCommission.objects.filter(order=order).count(), 1
        )

    def test_rate_change_does_not_mutate_snapshot(self):
        order = self._deliver(
            self._order(status=Order.Status.OUT_FOR_DELIVERY)
        )
        self.assertEqual(
            OrderCommission.objects.get(order=order).commission_amount,
            Decimal("10.00"),
        )

        set_store_rate(
            actor=self.developer,
            store=self.store,
            rate_percent="10",
        )

        commission = OrderCommission.objects.get(order=order)
        self.assertEqual(commission.rate_percent, Decimal("5.00"))
        self.assertEqual(commission.commission_amount, Decimal("10.00"))

        # A new delivery uses the new rate.
        second = self._deliver(
            self._order(status=Order.Status.OUT_FOR_DELIVERY)
        )
        self.assertEqual(
            OrderCommission.objects.get(order=second).commission_amount,
            Decimal("20.00"),
        )

    def test_historical_delivered_order_has_no_commission(self):
        # Simulates an order delivered before the feature existed.
        order = self._order(status=Order.Status.DELIVERED)
        self.assertFalse(OrderCommission.objects.filter(order=order).exists())


class CommissionPayoutTests(CommissionTestCase):
    def _deliver_with_due(self, subtotal="200.00"):
        return self._deliver(
            self._order(status=Order.Status.OUT_FOR_DELIVERY, subtotal=subtotal)
        )

    def test_full_and_partial_payments(self):
        self._deliver_with_due("200.00")  # due 10.00

        start, end = self._period()
        record_payout(
            actor=self.developer,
            developer=self.developer,
            store=self.store,
            amount="4.00",
            period_start=start,
            period_end=end,
        )
        summary = commission_summary(start=start, end=end)
        self.assertEqual(summary["due"], Decimal("10.00"))
        self.assertEqual(summary["paid"], Decimal("4.00"))
        self.assertEqual(summary["remaining"], Decimal("6.00"))

        record_payout(
            actor=self.developer,
            developer=self.developer,
            store=self.store,
            amount="6.00",
            period_start=start,
            period_end=end,
        )
        summary = commission_summary(start=start, end=end)
        self.assertEqual(summary["paid"], Decimal("10.00"))
        self.assertEqual(summary["remaining"], Decimal("0.00"))

    def test_payout_requires_platform_developer(self):
        start, end = self._period()
        with self.assertRaises(PermissionDenied):
            record_payout(
                actor=self.owner,
                developer=self.developer,
                store=self.store,
                amount="10.00",
                period_start=start,
                period_end=end,
            )

    def _period(self):
        today = timezone.localdate()
        start = today.replace(day=1)
        end = date(start.year + (start.month // 12), start.month % 12 + 1, 1)
        return start, end


class CommissionReportTests(CommissionTestCase):
    def _period(self):
        today = timezone.localdate()
        start = today.replace(day=1)
        end = date(start.year + (start.month // 12), start.month % 12 + 1, 1)
        return start, end

    def test_monthly_summary(self):
        self._deliver(self._order(status=Order.Status.OUT_FOR_DELIVERY))
        start, end = self._period()

        summary = commission_summary(start=start, end=end)
        self.assertEqual(summary["due"], Decimal("10.00"))

        # A past month has no accrual.
        past_start = date(start.year - 1, start.month, 1)
        past_end = date(start.year - 1, start.month % 12 + 1, 1)
        past = commission_summary(start=past_start, end=past_end)
        self.assertEqual(past["due"], Decimal("0.00"))

    def test_store_summaries(self):
        self._deliver(self._order(status=Order.Status.OUT_FOR_DELIVERY))
        start, end = self._period()

        rows = get_store_summaries(start=start, end=end)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["due"], Decimal("10.00"))
        self.assertEqual(rows[0]["store"], self.store)

    def test_sales_and_profit_unaffected(self):
        order = self._deliver(
            self._order(
                status=Order.Status.OUT_FOR_DELIVERY,
                subtotal="200.00",
                delivery_fee="50.00",
            )
        )
        start, end = self._period()

        sales = sales_report(start=start, end=end)
        self.assertEqual(sales["gross_sales"], Decimal("200.00"))
        self.assertEqual(sales["delivered_orders"], 1)

        profit = profit_report(start=start, end=end)
        # Commission is NOT subtracted from profit.
        self.assertEqual(profit["estimated_profit"], Decimal("130.00"))


class CommissionPermissionTests(CommissionTestCase):
    def test_dashboard_requires_platform_developer(self):
        from django.test import Client

        url = reverse("commissions:dashboard")

        # Customer keeps the original 403.
        customer_client = Client()
        customer_client.force_login(self.customer)
        self.assertEqual(customer_client.get(url).status_code, 403)

        # Store owner is denied via the friendly redirect (302) to home.
        owner_client = Client()
        owner_client.force_login(self.owner)
        response = owner_client.get(url)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse("catalog:home"))

        # Platform developer is allowed.
        developer_client = Client()
        developer_client.force_login(self.developer)
        self.assertEqual(developer_client.get(url).status_code, 200)

    def test_rate_change_requires_platform_developer(self):
        with self.assertRaises(PermissionDenied):
            set_store_rate(
                actor=self.owner,
                store=self.store,
                rate_percent="10",
            )

    def test_rate_bounds(self):
        with self.assertRaises(ValidationError):
            set_store_rate(
                actor=self.developer,
                store=self.store,
                rate_percent="150",
            )


class CommissionMonthlyAllocationTests(CommissionTestCase):
    """Payouts are allocated by period_start, not by the recorded date."""

    NOV = (date(2026, 11, 1), date(2026, 12, 1))
    DEC = (date(2026, 12, 1), date(2027, 1, 1))

    def _deliver_in_november(self, subtotal="200.00"):
        order = self._deliver(
            self._order(status=Order.Status.OUT_FOR_DELIVERY, subtotal=subtotal)
        )
        commission = OrderCommission.objects.get(order=order)
        OrderCommission.objects.filter(pk=commission.pk).update(
            created_at=timezone.make_aware(datetime(2026, 11, 15, 12, 0))
        )
        return commission

    def _pay(self, amount, *, period_start, period_end):
        return record_payout(
            actor=self.developer,
            developer=self.developer,
            store=self.store,
            amount=amount,
            period_start=period_start,
            period_end=period_end,
        )

    def test_november_due_paid_partially_in_december(self):
        self._deliver_in_november("200.00")  # due 10.00 in November

        # Payment allocated to November.
        payout = self._pay(
            "4.00", period_start=self.NOV[0], period_end=self.NOV[1]
        )
        self.assertEqual(payout.period_start, self.NOV[0])

        # Make the recorded date deterministic: 10 December 2026 (a later
        # month), independent of the date the suite runs.
        recorded_in_december = timezone.make_aware(
            datetime(2026, 12, 10, 12, 0)
        )
        CommissionPayout.objects.filter(pk=payout.pk).update(
            created_at=recorded_in_december
        )
        payout.refresh_from_db()

        # Recorded in December, i.e. outside November.
        self.assertEqual(payout.created_at.date(), date(2026, 12, 10))
        self.assertGreaterEqual(payout.created_at.date(), self.DEC[0])
        self.assertLess(payout.created_at.date(), self.DEC[1])
        # Not inside the November period it settles.
        self.assertNotIn(
            payout.created_at.date(),
            (self.NOV[0], date(2026, 11, 30)),
        )

        # November report still counts the December-recorded payout.
        nov = commission_summary(start=self.NOV[0], end=self.NOV[1])
        self.assertEqual(nov["due"], Decimal("10.00"))
        self.assertEqual(nov["paid"], Decimal("4.00"))
        self.assertEqual(nov["remaining"], Decimal("6.00"))

        # December report does NOT count it.
        dec = commission_summary(start=self.DEC[0], end=self.DEC[1])
        self.assertEqual(dec["paid"], Decimal("0.00"))

    def test_december_report_excludes_november_payout(self):
        self._deliver_in_november("200.00")
        self._pay("4.00", period_start=self.NOV[0], period_end=self.NOV[1])

        dec = commission_summary(start=self.DEC[0], end=self.DEC[1])
        self.assertEqual(dec["due"], Decimal("0.00"))
        self.assertEqual(dec["paid"], Decimal("0.00"))
        self.assertEqual(dec["remaining"], Decimal("0.00"))

    def test_prevent_paying_more_than_remaining(self):
        self._deliver_in_november("200.00")  # due 10.00
        self._pay("6.00", period_start=self.NOV[0], period_end=self.NOV[1])

        with self.assertRaises(ValidationError):
            self._pay(
                "5.00", period_start=self.NOV[0], period_end=self.NOV[1]
            )

        nov = commission_summary(start=self.NOV[0], end=self.NOV[1])
        self.assertEqual(nov["paid"], Decimal("6.00"))
        self.assertEqual(nov["remaining"], Decimal("4.00"))

    def test_invalid_period_rejected(self):
        self._deliver_in_november("200.00")
        # start not the first of the month
        with self.assertRaises(ValidationError):
            self._pay(
                "1.00",
                period_start=date(2026, 11, 2),
                period_end=date(2026, 12, 1),
            )
        # end not the first of the next month
        with self.assertRaises(ValidationError):
            self._pay(
                "1.00",
                period_start=date(2026, 11, 1),
                period_end=date(2026, 12, 15),
            )

    def test_multiple_partial_payments_same_period(self):
        self._deliver_in_november("200.00")  # due 10.00
        self._pay("3.00", period_start=self.NOV[0], period_end=self.NOV[1])
        self._pay("3.00", period_start=self.NOV[0], period_end=self.NOV[1])
        self._pay("4.00", period_start=self.NOV[0], period_end=self.NOV[1])

        nov = commission_summary(start=self.NOV[0], end=self.NOV[1])
        self.assertEqual(nov["paid"], Decimal("10.00"))
        self.assertEqual(nov["remaining"], Decimal("0.00"))
        self.assertEqual(
            CommissionPayout.objects.filter(
                period_start=self.NOV[0]
            ).count(),
            3,
        )


class MoneyFilterTests(TestCase):
    def test_two_decimals_with_dot(self):
        from .templatetags.money import money

        self.assertEqual(money(Decimal("3.5")), "3.50")
        self.assertEqual(money(Decimal("10")), "10.00")
        self.assertEqual(money(Decimal("0")), "0.00")
        self.assertEqual(money("3.567"), "3.57")
        self.assertEqual(money(Decimal("1.250")), "1.25")

    def test_invalid_value_passthrough(self):
        from .templatetags.money import money

        self.assertEqual(money("abc"), "abc")
        self.assertIsNone(money(None))


class CommissionDashboardFormatTests(CommissionTestCase):
    def test_dashboard_shows_order_number_and_two_decimals(self):
        order = self._deliver(
            self._order(status=Order.Status.OUT_FOR_DELIVERY, subtotal="200.00")
        )

        self.client.force_login(self.developer)
        response = self.client.get(reverse("commissions:dashboard"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, order.order_number)
        self.assertContains(response, "10.00 جنيه")