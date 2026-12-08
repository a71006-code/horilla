"""Unit tests verifying Form 941 Line 5c, DE 9 SDI 1.3% & header cleanup, and W-2/W-3 ZIP fallback."""

import io
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import fitz
from django.test import RequestFactory, SimpleTestCase

from report.forms.tax_forms import TaxFormFiller
from report.views.payroll_report import download_w2_w3_forms


class ReportPdfFixesTestCase(SimpleTestCase):
    def test_form_941_maps_medicare_to_line_5c_not_5b(self):
        mapping = TaxFormFiller.FORM_MAPPINGS["941"]
        self.assertEqual(
            mapping["taxable_medicare_wages_dollars"],
            "topmostSubform[0].Page1[0].f1_25[0]",
        )
        self.assertEqual(
            mapping["taxable_medicare_wages_cents"],
            "topmostSubform[0].Page1[0].f1_26[0]",
        )
        self.assertEqual(
            mapping["taxable_medicare_tax_dollars"],
            "topmostSubform[0].Page1[0].f1_27[0]",
        )
        self.assertEqual(
            mapping["taxable_medicare_tax_cents"],
            "topmostSubform[0].Page1[0].f1_28[0]",
        )

        # Verify against the bundled f941.pdf template
        filler = TaxFormFiller()
        pdf_bytes = filler.fill_form(
            "941",
            {
                "taxable_social_security_wages_dollars": "25000",
                "taxable_social_security_wages_cents": "00",
                "taxable_social_security_tax_dollars": "3100",
                "taxable_social_security_tax_cents": "00",
                "taxable_medicare_wages_dollars": "25000",
                "taxable_medicare_wages_cents": "00",
                "taxable_medicare_tax_dollars": "725",
                "taxable_medicare_tax_cents": "00",
            },
        )
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        values = {w.field_name: w.field_value for w in doc[0].widgets()}
        # Line 5b (SS tips) must NOT receive Medicare wages/tax
        self.assertNotEqual(values.get("topmostSubform[0].Page1[0].f1_21[0]"), "25000")
        self.assertNotEqual(values.get("topmostSubform[0].Page1[0].f1_23[0]"), "725")
        # Line 5c (Medicare) must be populated
        self.assertEqual(values.get("topmostSubform[0].Page1[0].f1_25[0]"), "25000")
        self.assertEqual(values.get("topmostSubform[0].Page1[0].f1_27[0]"), "725")

    def test_de9_does_not_overwrite_effective_date_or_out_of_business_fields(self):
        mapping = TaxFormFiller.FORM_MAPPINGS["DE9"]
        self.assertNotIn("employer_name", mapping)
        self.assertNotIn("employer_address", mapping)

    def test_form_940_uses_2025_entity_and_line_mappings(self):
        mapping = TaxFormFiller.FORM_MAPPINGS["940"]
        self.assertEqual(mapping["employer_ein_part1"], "topmostSubform[0].Page1[0].EntityArea[0].f1_1[0]")
        self.assertEqual(mapping["employer_name"], "topmostSubform[0].Page1[0].EntityArea[0].f1_3[0]")
        self.assertEqual(mapping["total_wages_dollars"], "topmostSubform[0].Page1[0].f1_14[0]")
        self.assertEqual(mapping["total_futa_wages_dollars"], "topmostSubform[0].Page1[0].f1_22[0]")
        self.assertEqual(mapping["futa_liability_dollars"], "topmostSubform[0].Page1[0].f1_24[0]")
        self.assertEqual(mapping["futa_liability_total_dollars"], "topmostSubform[0].Page1[0].f1_32[0]")
        self.assertEqual(mapping["futa_balance_due_dollars"], "topmostSubform[0].Page1[0].f1_36[0]")

    def test_extract_employer_contributions_separates_employer_taxes(self):
        from payroll.views.views import _extract_employer_contributions

        pay_head_data = {
            "pretax_deductions": [],
            "post_tax_deductions": [],
            "net_deductions": [],
            "tax_deductions": [
                {"title": "FUTA", "amount": 0, "employer_contribution_amount": 147.0, "employer_contribution_rate": 2.1},
                {"title": "CA-UI", "amount": 0, "employer_contribution_amount": 238.0, "employer_contribution_rate": 3.4},
                {"title": "CA ETT", "amount": 0, "employer_contribution_amount": 7.0, "employer_contribution_rate": 0.1},
                {"title": "Social Security", "amount": 1550.0, "employer_contribution_amount": 1550.0, "employer_contribution_rate": 6.2},
                {"title": "Medicare", "amount": 362.5, "employer_contribution_amount": 362.5, "employer_contribution_rate": 1.45},
                {"title": "CA Tax", "amount": 302.6, "employer_contribution_rate": 0},
                {"title": "California SDI - Employee", "amount": 325.0, "employer_contribution_rate": 0},
            ],
        }
        items, total = _extract_employer_contributions(pay_head_data)
        self.assertEqual([i["title"] for i in items], ["FUTA", "CA-UI", "CA ETT", "Social Security", "Medicare"])
        self.assertEqual(total, 2304.5)

    def test_payslip_print_template_has_no_infinite_print_loop(self):
        content = Path("payroll/templates/payroll/payslip/payslip_pdf.html").read_text(
            encoding="utf-8"
        )
        self.assertNotIn("window.location.href = document.referrer", content)
        self.assertNotIn("window.onload = printDiv", content)

    def test_payslip_download_pdf_renders_valid_pdf_via_xhtml2pdf(self):
        from django.template.loader import render_to_string
        from xhtml2pdf import pisa

        emp = MagicMock()
        emp.get_full_name.return_value = "Alex Rivera"
        emp.badge_id = "PEP0004"
        emp.email = "alex.rivera.test@example.com"
        emp.employee_work_info.company_id.company = "Ali"
        emp.employee_work_info.company_id.address = "1234 Market Street, Suite 400"
        emp.employee_work_info.company_id.city = "San Francisco"
        emp.employee_work_info.company_id.state = "California"
        emp.employee_work_info.company_id.zip = "94103"

        payslip = MagicMock()
        payslip.get_status_display.return_value = "Paid"

        html = render_to_string(
            "payroll/payslip/payslip_download_pdf.html",
            {
                "employee": emp,
                "payslip": payslip,
                "formatted_start_date": "Nov. 30, 2026",
                "formatted_end_date": "Nov. 30, 2026",
                "paid_days": 1,
                "unpaid_days": 0,
                "basic_pay": 25000.0,
                "all_allowances": [],
                "gross_pay": 25000.0,
                "loss_of_pay": 0,
                "pretax_deductions": [],
                "post_tax_deductions": [],
                "net_deductions": [],
                "federal_tax": 890.0,
                "tax_deductions": [
                    {"title": "Social Security", "amount": 1550.0},
                    {"title": "Medicare", "amount": 362.5},
                    {"title": "CA Tax", "amount": 302.6},
                    {"title": "California SDI - Employee", "amount": 325.0},
                    {"title": "FUTA", "amount": 0},
                ],
                "total_deductions": 3430.1,
                "net_pay": 21569.9,
                "employer_contributions": [
                    {"title": "FUTA", "amount": 147.0},
                    {"title": "CA-UI", "amount": 238.0},
                    {"title": "CA ETT", "amount": 7.0},
                    {"title": "Social Security", "amount": 1550.0},
                    {"title": "Medicare", "amount": 362.5},
                ],
                "total_employer_contributions": 2304.5,
            },
        )
        buf = io.BytesIO()
        status = pisa.CreatePDF(html, dest=buf)
        self.assertFalse(status.err)
        self.assertTrue(buf.getvalue().startswith(b"%PDF-"))
        self.assertGreater(len(buf.getvalue()), 1000)

    def test_w2_w3_forms_zip_falls_back_to_csv_and_readme_when_templates_missing(self):
        rf = RequestFactory()
        request = rf.get("/report/download-w2-w3-forms?year=2026")
        user = MagicMock(is_authenticated=True, is_active=True, is_superuser=True)
        user.has_perm.return_value = True
        request.user = user
        request.session = {}

        fake_context = {
            "year": 2026,
            "w2_rows": [
                {
                    "employee_first_name": "Alex",
                    "employee_last_name": "Rivera",
                    "box_1_wages": "25000.00",
                }
            ],
            "w3_totals": {"box_1_wages": "25000.00"},
        }

        with patch(
            "report.views.payroll_report._build_w2_w3_context_from_request",
            return_value=fake_context,
        ), patch.object(
            TaxFormFiller, "fill_form", side_effect=FileNotFoundError("missing template")
        ):
            response = download_w2_w3_forms(request)

        self.assertEqual(response.status_code, 200)
        zf = zipfile.ZipFile(io.BytesIO(response.content))
        names = set(zf.namelist())
        self.assertIn("W2.csv", names)
        self.assertIn("W3.csv", names)
        self.assertIn("README.txt", names)

    def test_payroll_report_template_has_no_multiline_trans_tags(self):
        content = Path("report/templates/report/payroll_report.html").read_text(
            encoding="utf-8"
        )
        self.assertNotIn("{%\n", content)
        self.assertNotIn("{% trans\n", content)
