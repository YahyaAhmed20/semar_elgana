from decimal import Decimal

from django.test import TestCase

from catalog.templatetags.qty import qty


class QtyFilterTests(TestCase):

    def test_strips_trailing_zeros(self):
        self.assertEqual(qty(Decimal("10.000")), "10")
        self.assertEqual(qty(Decimal("1.000")), "1")
        self.assertEqual(qty(Decimal("0.500")), "0.5")
        self.assertEqual(qty(Decimal("1.250")), "1.25")
        self.assertEqual(qty(Decimal("0.000")), "0")

    def test_preserves_fractional_value(self):
        self.assertEqual(qty(Decimal("1.250")), "1.25")
        self.assertEqual(qty(Decimal("0.750")), "0.75")

    def test_non_numeric_and_none(self):
        self.assertEqual(qty("—"), "—")
        self.assertEqual(qty(None), "")