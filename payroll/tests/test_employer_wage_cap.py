"""Unit tests for annual YTD wage base caps in calculate_employer_contribution."""

from datetime import date
from unittest.mock import MagicMock, patch

from django.test import SimpleTestCase

from payroll.methods.methods import calculate_employer_contribution


def _make_deduction(*, ded_id, title, employer_rate, has_max_limit, maximum_amount, based_on="gross_pay"):
    ded = MagicMock()
    ded.id = ded_id
    ded.title = title
    ded.employer_rate = employer_rate
    ded.has_max_limit = has_max_limit
    ded.maximum_amount = maximum_amount
    ded.based_on = based_on
    return ded


class EmployerWageCapTestCase(SimpleTestCase):
    def _run_calc(self, *, gross_pay, deductions, prior_ytd=0.0):
        ded_by_id = {d.id: d for d in deductions}
        data = {
            "employee": MagicMock(id=4),
            "start_date": date(2026, 11, 30),
            "end_date": date(2026, 11, 30),
            "pay_data": {
                "gross_pay": gross_pay,
                "basic_pay": gross_pay,
                "pretax_deductions": [],
                "post_tax_deductions": [],
                "net_deductions": [],
                "tax_deductions": [
                    {
                        "deduction_id": d.id,
                        "title": d.title,
                        "employer_contribution_rate": d.employer_rate,
                        "amount": 0.0,
                    }
                    for d in deductions
                ],
            },
        }

        def fake_filter(id):
            qs = MagicMock()
            qs.first.return_value = ded_by_id.get(id)
            return qs

        with patch("payroll.methods.methods.Deduction.objects.filter", side_effect=fake_filter), patch(
            "payroll.methods.methods._get_prior_ytd_wages", return_value=prior_ytd
        ):
            calculate_employer_contribution(data)

        return {
            item["title"]: item["employer_contribution_amount"]
            for item in data["pay_data"]["tax_deductions"]
        }

    def test_single_25000_check_caps_futa_caui_caett_at_7000(self):
        deductions = [
            _make_deduction(ded_id=8, title="FUTA", employer_rate=2.1, has_max_limit=True, maximum_amount=7000.0),
            _make_deduction(ded_id=9, title="CA-UI", employer_rate=3.4, has_max_limit=True, maximum_amount=7000.0),
            _make_deduction(ded_id=10, title="CA ETT", employer_rate=0.1, has_max_limit=True, maximum_amount=7000.0),
            _make_deduction(ded_id=3, title="Social Security", employer_rate=6.2, has_max_limit=True, maximum_amount=184500.0),
            _make_deduction(ded_id=5, title="Medicare", employer_rate=1.45, has_max_limit=False, maximum_amount=None),
        ]
        result = self._run_calc(gross_pay=25000.0, deductions=deductions, prior_ytd=0.0)
        self.assertEqual(result["FUTA"], 147.0)
        self.assertEqual(result["CA-UI"], 238.0)
        self.assertEqual(result["CA ETT"], 7.0)
        self.assertEqual(result["Social Security"], 1550.0)
        self.assertEqual(result["Medicare"], 362.5)

    def test_multi_check_ytd_cap_crossing_and_exhaustion(self):
        deductions = [
            _make_deduction(ded_id=8, title="FUTA", employer_rate=2.1, has_max_limit=True, maximum_amount=7000.0),
            _make_deduction(ded_id=9, title="CA-UI", employer_rate=3.4, has_max_limit=True, maximum_amount=7000.0),
            _make_deduction(ded_id=10, title="CA ETT", employer_rate=0.1, has_max_limit=True, maximum_amount=7000.0),
        ]
        # Prior YTD $5,000 + current $5,000 => only $2,000 taxable
        crossing = self._run_calc(gross_pay=5000.0, deductions=deductions, prior_ytd=5000.0)
        self.assertEqual(crossing["FUTA"], 42.0)
        self.assertEqual(crossing["CA-UI"], 68.0)
        self.assertEqual(crossing["CA ETT"], 2.0)

        # Prior YTD $10,000 => cap exhausted, $0.00 taxable
        exhausted = self._run_calc(gross_pay=5000.0, deductions=deductions, prior_ytd=10000.0)
        self.assertEqual(exhausted["FUTA"], 0.0)
        self.assertEqual(exhausted["CA-UI"], 0.0)
        self.assertEqual(exhausted["CA ETT"], 0.0)

    def test_social_security_cap_crossing(self):
        deductions = [
            _make_deduction(ded_id=3, title="Social Security", employer_rate=6.2, has_max_limit=True, maximum_amount=184500.0),
            _make_deduction(ded_id=5, title="Medicare", employer_rate=1.45, has_max_limit=False, maximum_amount=None),
        ]
        # Prior YTD $180,000 + current $10,000 => $4,500 taxable for SS, $10,000 for Medicare
        result = self._run_calc(gross_pay=10000.0, deductions=deductions, prior_ytd=180000.0)
        self.assertEqual(result["Social Security"], 279.0)
        self.assertEqual(result["Medicare"], 145.0)
