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
        self.assertIn("$25,000.00", html)
        self.assertIn("$21,569.90", html)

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

    def test_fw2_pdf_populates_all_copies_with_formatted_values(self):
        filler = TaxFormFiller()
        row = {
            "tax_year": 2026,
            "employer_ein": "12-3456789",
            "employer_state_id": "123-4567-8",
            "employer_name": "Ali",
            "employer_address": "1234 Market Street, Suite 400",
            "employer_city": "San Francisco",
            "employer_state": "CA",
            "employer_zip": "94103",
            "employee_ssn": "111-22-3333",
            "employee_first_name": "Alex",
            "employee_last_name": "Rivera",
            "employee_address": "500 Broadway",
            "employee_city": "Oakland",
            "employee_state": "CA",
            "employee_zip": "94607",
            "box_1_wages": 25000.0,
            "box_2_federal_income_tax": 890.0,
            "box_3_social_security_wages": 25000.0,
            "box_4_social_security_tax": 1550.0,
            "box_5_medicare_wages": 25000.0,
            "box_6_medicare_tax": 362.5,
            "state_code": "CA",
            "box_16_state_wages": 25000.0,
            "box_17_state_income_tax": 302.6,
            "box_14_label": "CASDI",
            "box_14_amount": 325.0,
        }
        pdf_bytes = filler.fill_form("W2", row)
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")

        # Check CopyA (page idx 1) and CopyB (page idx 3) and CopyC (page idx 5)
        for page_idx, prefix in ((1, "f1"), (3, "f2"), (5, "f2")):
            values = {w.field_name: w.field_value for w in doc[page_idx].widgets()}
            copy_name = {1: "CopyA", 3: "CopyB", 5: "CopyC"}[page_idx]
            base = f"topmostSubform[0].{copy_name}[0].{copy_name}_Top[0]"
            self.assertEqual(values.get(f"{base}.BoxA_ReadOrder[0].{prefix}_01[0]"), "111-22-3333")
            self.assertEqual(values.get(f"{base}.Col_Left[0].{prefix}_02[0]"), "12-3456789")
            self.assertIn("Ali", values.get(f"{base}.Col_Left[0].{prefix}_03[0]", ""))
            self.assertEqual(values.get(f"{base}.Col_Left[0].FirstName_ReadOrder[0].{prefix}_05[0]"), "Alex")
            self.assertEqual(values.get(f"{base}.Col_Left[0].LastName_ReadOrder[0].{prefix}_06[0]"), "Rivera")
            self.assertEqual(values.get(f"{base}.Col_Right[0].Box1_ReadOrder[0].{prefix}_09[0]"), "25000.00")
            self.assertEqual(values.get(f"{base}.Col_Right[0].{prefix}_10[0]"), "890.00")
            self.assertEqual(values.get(f"{base}.Col_Right[0].Box3_ReadOrder[0].{prefix}_11[0]"), "25000.00")
            self.assertEqual(values.get(f"{base}.Col_Right[0].{prefix}_12[0]"), "1550.00")
            self.assertEqual(values.get(f"{base}.Col_Right[0].Box5_ReadOrder[0].{prefix}_13[0]"), "25000.00")
            self.assertEqual(values.get(f"{base}.Col_Right[0].{prefix}_14[0]"), "362.50")
            self.assertEqual(values.get(f"{base}.Col_Right[0].{prefix}_28[0]"), "CASDI 325.00")
            self.assertEqual(values.get(f"{base}.Boxes15_ReadOrder[0].Box15_ReadOrder[0].{prefix}_31[0]"), "CA")
            self.assertEqual(values.get(f"{base}.Boxes15_ReadOrder[0].{prefix}_32[0]"), "123-4567-8")
            self.assertEqual(values.get(f"{base}.Box16_ReadOrder[0].{prefix}_35[0]"), "25000.00")
            self.assertEqual(values.get(f"{base}.Box17_ReadOrder[0].{prefix}_37[0]"), "302.60")

    def test_fw3_pdf_populates_all_boxes_and_checkboxes(self):
        filler = TaxFormFiller()
        w3_totals = {
            "tax_year": 2026,
            "employer_ein": "12-3456789",
            "employer_state_id": "123-4567-8",
            "employer_name": "Ali",
            "employer_address": "1234 Market Street, Suite 400",
            "employer_city": "San Francisco",
            "employer_state": "CA",
            "employer_zip": "94103",
            "employee_count": 1,
            "state_code": "CA",
            "box_1_wages": 25000.0,
            "box_2_federal_income_tax": 890.0,
            "box_3_social_security_wages": 25000.0,
            "box_4_social_security_tax": 1550.0,
            "box_5_medicare_wages": 25000.0,
            "box_6_medicare_tax": 362.5,
            "box_16_state_wages": 25000.0,
            "box_17_state_income_tax": 302.6,
            "employer_contact_person": "Jane Doe",
            "employer_phone": "415-555-0100",
        }
        pdf_bytes = filler.fill_form("W3", w3_totals)
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        values = {w.field_name: w.field_value for w in doc[1].widgets()}

        self.assertEqual(values.get("topmostSubform[0].Page1[0].bKind_ReadOrder[0].b941[0].c1_1[0]"), "1")
        self.assertEqual(values.get("topmostSubform[0].Page1[0].bKindOfEmployer_ReadOrder[0].EmployerCheckboxes[0].None[0].c1_2[0]"), "1")
        self.assertEqual(values.get("topmostSubform[0].Page1[0].BoxesC-H[0].f1_02[0]"), "1")
        self.assertEqual(values.get("topmostSubform[0].Page1[0].BoxesC-H[0].f1_04[0]"), "12-3456789")
        self.assertEqual(values.get("topmostSubform[0].Page1[0].BoxesC-H[0].f1_05[0]"), "Ali")
        self.assertIn("1234 Market Street", values.get("topmostSubform[0].Page1[0].BoxesC-H[0].f1_06[0]", ""))
        self.assertEqual(values.get("topmostSubform[0].Page1[0].Boxes1-14[0].f1_08[0]"), "25000.00")
        self.assertEqual(values.get("topmostSubform[0].Page1[0].Boxes1-14[0].f1_09[0]"), "890.00")
        self.assertEqual(values.get("topmostSubform[0].Page1[0].Boxes1-14[0].f1_10[0]"), "25000.00")
        self.assertEqual(values.get("topmostSubform[0].Page1[0].Boxes1-14[0].f1_11[0]"), "1550.00")
        self.assertEqual(values.get("topmostSubform[0].Page1[0].Boxes1-14[0].f1_12[0]"), "25000.00")
        self.assertEqual(values.get("topmostSubform[0].Page1[0].Boxes1-14[0].f1_13[0]"), "362.50")
        self.assertEqual(values.get("topmostSubform[0].Page1[0].f1_23[0]"), "CA")
        self.assertEqual(values.get("topmostSubform[0].Page1[0].f1_24[0]"), "123-4567-8")
        self.assertEqual(values.get("topmostSubform[0].Page1[0].f1_25[0]"), "25000.00")
        self.assertEqual(values.get("topmostSubform[0].Page1[0].f1_26[0]"), "302.60")
        self.assertEqual(values.get("topmostSubform[0].Page1[0].f1_29[0]"), "Jane Doe")
        self.assertEqual(values.get("topmostSubform[0].Page1[0].f1_30[0]"), "415-555-0100")

    def test_w2_w3_forms_zip_includes_filled_w2_and_w3_pdf(self):
        rf = RequestFactory()
        request = rf.get("/report/download-w2-w3-forms?tax_year=2026")
        user = MagicMock(is_authenticated=True, is_active=True, is_superuser=True)
        user.has_perm.return_value = True
        request.user = user
        request.session = {}

        fake_context = {
            "w2_rows": [
                {
                    "tax_year": 2026,
                    "employer_ein": "12-3456789",
                    "employer_name": "Ali",
                    "employee_first_name": "Alex",
                    "employee_last_name": "Rivera",
                    "box_1_wages": 25000.0,
                    "box_2_federal_income_tax": 890.0,
                    "box_3_social_security_wages": 25000.0,
                    "box_4_social_security_tax": 1550.0,
                    "box_5_medicare_wages": 25000.0,
                    "box_6_medicare_tax": 362.5,
                    "state_code": "CA",
                    "box_16_state_wages": 25000.0,
                    "box_17_state_income_tax": 302.6,
                    "box_14_label": "CASDI",
                    "box_14_amount": 325.0,
                }
            ],
            "w3_totals": {
                "tax_year": 2026,
                "employer_ein": "12-3456789",
                "employer_name": "Ali",
                "employee_count": 1,
                "state_code": "CA",
                "box_1_wages": 25000.0,
                "box_2_federal_income_tax": 890.0,
                "box_3_social_security_wages": 25000.0,
                "box_4_social_security_tax": 1550.0,
                "box_5_medicare_wages": 25000.0,
                "box_6_medicare_tax": 362.5,
                "box_16_state_wages": 25000.0,
                "box_17_state_income_tax": 302.6,
            },
        }

        with patch(
            "report.views.payroll_report._build_w2_w3_context_from_request",
            return_value=fake_context,
        ), patch("report.views.payroll_report._get_payroll_settings", return_value=None):
            response = download_w2_w3_forms(request)

        self.assertEqual(response.status_code, 200)
        zf = zipfile.ZipFile(io.BytesIO(response.content))
        names = set(zf.namelist())
        self.assertIn("W2_Alex_Rivera.pdf", names)
        self.assertIn("W3.pdf", names)
        self.assertTrue(zf.read("W2_Alex_Rivera.pdf").startswith(b"%PDF-"))
        self.assertTrue(zf.read("W3.pdf").startswith(b"%PDF-"))

        w3_doc = fitz.open(stream=zf.read("W3.pdf"), filetype="pdf")
        w3_values = {w.field_name: w.field_value for w in w3_doc[1].widgets()}
        self.assertEqual(w3_values.get("topmostSubform[0].Page1[0].Boxes1-14[0].f1_08[0]"), "25000.00")
        self.assertEqual(w3_values.get("topmostSubform[0].Page1[0].Boxes1-14[0].f1_09[0]"), "890.00")

    def test_w2_w3_forms_zip_includes_w3_summary_pdf_when_fw3_missing(self):
        rf = RequestFactory()
        request = rf.get("/report/download-w2-w3-forms?tax_year=2026")
        user = MagicMock(is_authenticated=True, is_active=True, is_superuser=True)
        user.has_perm.return_value = True
        request.user = user
        request.session = {}

        fake_context = {
            "w2_rows": [{"tax_year": 2026, "employee_first_name": "Alex", "employee_last_name": "Rivera", "box_1_wages": 25000.0}],
            "w3_totals": {"tax_year": 2026, "employer_name": "Ali", "employee_count": 1, "box_1_wages": 25000.0},
        }
        orig_fill = TaxFormFiller.fill_form

        def fake_fill(self, form_type, data):
            if form_type == "W3":
                raise FileNotFoundError("missing fw3")
            return orig_fill(self, form_type, data)

        with patch(
            "report.views.payroll_report._build_w2_w3_context_from_request",
            return_value=fake_context,
        ), patch("report.views.payroll_report._get_payroll_settings", return_value=None), patch.object(
            TaxFormFiller, "fill_form", new=fake_fill
        ):
            response = download_w2_w3_forms(request)

        zf = zipfile.ZipFile(io.BytesIO(response.content))
        names = set(zf.namelist())
        self.assertIn("W2_Alex_Rivera.pdf", names)
        self.assertIn("W3_Summary.pdf", names)

    def test_payroll_summary_view_and_pdf_render_totals_and_breakdowns(self):
        from datetime import date
        from report.views.payroll_report import payroll_summary, payroll_summary_pdf

        rf = RequestFactory()
        user = MagicMock(is_authenticated=True, is_active=True, is_superuser=True)
        user.has_perm.return_value = True

        emp = MagicMock(id=4, badge_id="PEP0004")
        emp.get_full_name.return_value = "Alex Rivera"
        ps = MagicMock(
            id=27,
            employee_id=emp,
            basic_pay=25000.0,
            gross_pay=25000.0,
            deduction=3430.1,
            net_pay=21569.9,
            start_date=date(2026, 11, 30),
            end_date=date(2026, 11, 30),
            pay_head_data={
                "allowances": [],
                "federal_tax": 890.0,
                "loss_of_pay": 0,
                "pretax_deductions": [],
                "post_tax_deductions": [],
                "basic_pay_deductions": [],
                "gross_pay_deductions": [],
                "net_deductions": [],
                "tax_deductions": [
                    {"title": "Social Security", "amount": 1550.0, "employer_contribution_amount": 1550.0},
                    {"title": "Medicare", "amount": 362.5, "employer_contribution_amount": 362.5},
                    {"title": "CA Tax", "amount": 302.6, "employer_contribution_amount": 0.0},
                    {"title": "California SDI - Employee", "amount": 325.0, "employer_contribution_amount": 0.0},
                    {"title": "FUTA", "amount": 0.0, "employer_contribution_amount": 147.0},
                    {"title": "CA-UI", "amount": 0.0, "employer_contribution_amount": 238.0},
                    {"title": "CA ETT", "amount": 0.0, "employer_contribution_amount": 7.0},
                ],
            },
        )
        with patch("report.views.payroll_report._filtered_payslips_from_request", return_value=[ps]), patch(
            "report.views.payroll_report._get_selected_company", return_value=MagicMock(company="Ali", company_registration_number="94-1234567", address="1234 Market St", city="SF", state="CA", zip="94103")
        ), patch("report.views.payroll_report.PayrollSettings") as mock_settings:
            mock_settings.objects.first.return_value = MagicMock(currency_symbol="$")

            from django.http import HttpResponse
            from django.template.loader import get_template
            from report.views.payroll_report import _build_payroll_summary_context

            html_req = rf.get("/report/payroll-summary/")
            html_req.user = user
            html_req.session = MagicMock()
            html_req.session.get.return_value = None
            html_req.session.session_key = "test-session"

            # Verify template compiles cleanly and context has exact totals/breakdowns
            from django.template.loader import render_to_string
            import fitz

            get_template("report/payroll_summary.html")
            with patch("report.forms.year_end_tax._company_employer_state_id", return_value="123-4567-8"):
                ctx = _build_payroll_summary_context(html_req)

            self.assertEqual(ctx["totals"]["gross_pay"], 25000.0)
            self.assertEqual(ctx["totals"]["employee_deductions"], 3430.1)
            self.assertEqual(ctx["totals"]["net_pay"], 21569.9)
            self.assertEqual(ctx["totals"]["employer_taxes"], 2304.5)
            self.assertEqual(ctx["totals"]["total_payroll_cost"], 27304.5)
            self.assertEqual(ctx["agency"]["eftps_941_total"], 4715.0)
            self.assertEqual(ctx["agency"]["eftps_940_futa"], 147.0)
            self.assertEqual(ctx["agency"]["eftps_total"], 4862.0)
            self.assertEqual(ctx["agency"]["ca_edd_total"], 872.6)
            self.assertEqual(ctx["agency"]["combined_agency_total"], 5734.6)

            emp_row = ctx["employee_rows"][0]
            self.assertEqual(emp_row["employee_name"], "Alex Rivera")
            self.assertEqual(emp_row["fit"], 890.0)
            self.assertEqual(emp_row["ee_ss"], 1550.0)
            self.assertEqual(emp_row["ee_med"], 362.5)
            self.assertEqual(emp_row["ca_pit"], 302.6)
            self.assertEqual(emp_row["ca_sdi"], 325.0)
            self.assertEqual(emp_row["ytd_gross_pay"], 25000.0)

            rendered_pdf_html = render_to_string("report/payroll_summary_pdf.html", ctx)
            self.assertIn("Agency Tax Liability Summary", rendered_pdf_html)
            self.assertIn("$25,000.00", rendered_pdf_html)
            self.assertIn("$4,862.00", rendered_pdf_html)
            self.assertIn("$872.60", rendered_pdf_html)
            self.assertIn("$0.00", rendered_pdf_html)
            self.assertNotIn("Record confirmed deposit", rendered_pdf_html)

            with patch("report.views.payroll_report.render") as mock_render:
                mock_render.return_value = HttpResponse("ok")
                html_resp = payroll_summary(html_req)
                self.assertEqual(html_resp.status_code, 200)
                self.assertEqual(mock_render.call_args.args[1], "report/payroll_summary.html")

            pdf_req = rf.get("/report/payroll-summary-pdf/")
            pdf_req.user = user
            pdf_req.session = html_req.session
            with patch("report.forms.year_end_tax._company_employer_state_id", return_value="123-4567-8"):
                pdf_resp = payroll_summary_pdf(pdf_req)
            self.assertEqual(pdf_resp.status_code, 200)
            self.assertEqual(pdf_resp["Content-Type"], "application/pdf")
            self.assertTrue(pdf_resp.content.startswith(b"%PDF-"))

            doc = fitz.open(stream=pdf_resp.content, filetype="pdf")
            pdf_text = "\n".join(page.get_text() for page in doc)
            doc.close()
            self.assertIn("$25,000.00", pdf_text)
            self.assertIn("$4,862.00", pdf_text)
            self.assertIn("$872.60", pdf_text)
            self.assertIn("$5,734.60", pdf_text)
            self.assertIn("$21,569.90", pdf_text)
            self.assertIn("$27,304.50", pdf_text)
            self.assertIn("94-1234567", pdf_text)
            self.assertIn("Alex Rivera", pdf_text)

    def test_accounting_template_filters_format_currency_numbers_and_counts(self):
        from decimal import Decimal
        from payroll.templatetags.payrollfilters import acct_currency, acct_int, acct_number

        self.assertEqual(acct_currency(25000), "$25,000.00")
        self.assertEqual(acct_currency(1250000.5), "$1,250,000.50")
        self.assertEqual(acct_currency(-1234.5), "($1,234.50)")
        self.assertEqual(acct_currency(0), "$0.00")
        self.assertEqual(acct_currency(Decimal("-0.001")), "$0.00")
        self.assertEqual(acct_currency(None), "$0.00")
        self.assertEqual(acct_currency(500, "€"), "€500.00")

        self.assertEqual(acct_number(25000), "25,000.00")
        self.assertEqual(acct_number(-42.1), "(42.10)")
        self.assertEqual(acct_number(0), "0.00")

        self.assertEqual(acct_int(1), "1")
        self.assertEqual(acct_int(1250), "1,250")
        self.assertEqual(acct_int(None), "0")

    def test_classify_tax_reporting_type_and_ytd_accumulation(self):
        from datetime import date
        from payroll.methods.tax_reporting import classify_tax_reporting_type
        from report.views.payroll_report import _build_payroll_summary_context

        self.assertEqual(classify_tax_reporting_type("Social Security"), "FICA_SS")
        self.assertEqual(classify_tax_reporting_type("Medicare"), "FICA_MED")
        self.assertEqual(classify_tax_reporting_type("FUTA"), "FUTA")
        self.assertEqual(classify_tax_reporting_type("CA-UI"), "CA_UI")
        self.assertEqual(classify_tax_reporting_type("CA ETT"), "CA_ETT")
        self.assertEqual(classify_tax_reporting_type("CA Tax"), "CA_PIT")
        self.assertEqual(classify_tax_reporting_type("California SDI - Employee"), "CA_SDI")
        self.assertEqual(classify_tax_reporting_type("Custom", "FUTA"), "FUTA")

        rf = RequestFactory()
        user = MagicMock(is_authenticated=True, is_active=True, is_superuser=True)
        user.has_perm.return_value = True
        emp = MagicMock(id=4, badge_id="PEP0004")
        emp.get_full_name.return_value = "Alex Rivera"

        q1_ps = MagicMock(
            id=10,
            employee_id=emp,
            basic_pay=10000.0,
            gross_pay=10000.0,
            deduction=1000.0,
            net_pay=9000.0,
            start_date=date(2026, 3, 15),
            end_date=date(2026, 3, 31),
            pay_head_data={
                "allowances": [],
                "federal_tax": 500.0,
                "tax_deductions": [
                    {"title": "CA Tax", "amount": 200.0, "employer_contribution_amount": 0.0},
                    {"title": "FUTA", "amount": 0.0, "employer_contribution_amount": 60.0},
                ],
            },
        )
        q4_ps = MagicMock(
            id=27,
            employee_id=emp,
            basic_pay=25000.0,
            gross_pay=25000.0,
            deduction=3430.1,
            net_pay=21569.9,
            start_date=date(2026, 11, 30),
            end_date=date(2026, 11, 30),
            pay_head_data={
                "allowances": [],
                "federal_tax": 890.0,
                "tax_deductions": [
                    {"title": "Social Security", "amount": 1550.0, "employer_contribution_amount": 1550.0},
                    {"title": "Medicare", "amount": 362.5, "employer_contribution_amount": 362.5},
                    {"title": "CA Tax", "amount": 302.6, "employer_contribution_amount": 0.0},
                    {"title": "California SDI - Employee", "amount": 325.0, "employer_contribution_amount": 0.0},
                    {"title": "FUTA", "amount": 0.0, "employer_contribution_amount": 147.0},
                    {"title": "CA-UI", "amount": 0.0, "employer_contribution_amount": 238.0},
                    {"title": "CA ETT", "amount": 0.0, "employer_contribution_amount": 7.0},
                ],
            },
        )

        req = rf.get("/report/payroll-summary/?start_date_from=2026-10-01&start_date_till=2026-12-31")
        req.user = user
        req.session = MagicMock()
        req.session.get.return_value = None

        with patch("report.views.payroll_report._filtered_payslips_from_request", return_value=[q4_ps]), patch(
            "report.views.payroll_report._ytd_payslips_for_summary", return_value=[q1_ps, q4_ps]
        ), patch(
            "report.views.payroll_report._get_selected_company", return_value=MagicMock(company="Ali", address="1234 Market St", city="SF", state="CA", zip="94103")
        ), patch("report.views.payroll_report.PayrollSettings") as mock_settings, patch(
            "report.forms.year_end_tax._company_employer_state_id", return_value="123-4567-8"
        ):
            mock_settings.objects.first.return_value = MagicMock(currency_symbol="$")
            ctx = _build_payroll_summary_context(req)

        self.assertEqual(ctx["totals"]["gross_pay"], 25000.0)
        self.assertEqual(ctx["ytd_totals"]["gross_pay"], 35000.0)
        self.assertEqual(ctx["agency"]["eftps_total"], 4862.0)
        self.assertEqual(ctx["ytd_agency"]["eftps_total"], 5422.0)
        self.assertEqual(ctx["agency"]["ca_edd_total"], 872.6)
        self.assertEqual(ctx["ytd_agency"]["ca_edd_total"], 1072.6)
        self.assertEqual(ctx["employee_rows"][0]["ytd_gross_pay"], 35000.0)

    def test_w2_w3_context_subtracts_pretax_deductions_and_uses_2026_ss_fallback(self):
        from datetime import date
        from report.forms.year_end_tax import build_w2_w3_context

        payslip_qs = MagicMock()
        payslip_qs.exists.return_value = True
        payslip_qs.values.return_value = [
            {
                "id": 1,
                "employee_id": 4,
                "employee_id__employee_first_name": "Alex",
                "employee_id__employee_last_name": "Rivera",
                "employee_id__ssn": "111-22-3333",
                "employee_id__address": "500 Broadway",
                "employee_id__city": "Oakland",
                "employee_id__state": "CA",
                "employee_id__zip": "94607",
                "start_date": date(2026, 11, 30),
                "end_date": date(2026, 11, 30),
                "gross_pay": 200000.0,
                "pay_head_data": {
                    "federal_tax": 10000.0,
                    "pretax_deductions": [{"deduction_id": 99, "title": "401k", "amount": 5000.0}],
                    "tax_deductions": [
                        {"deduction_id": 101, "amount": 11439.0},
                        {"deduction_id": 102, "amount": 2900.0},
                        {"deduction_id": 103, "amount": 8000.0},
                        {"deduction_id": 104, "amount": 2600.0},
                    ],
                },
            }
        ]
        deduction_rows = [
            {"id": 99, "title": "401k", "tax_reporting_type": None, "has_max_limit": False, "maximum_amount": None},
            {"id": 101, "title": "Social Security", "tax_reporting_type": None, "has_max_limit": False, "maximum_amount": None},
            {"id": 102, "title": "Medicare", "tax_reporting_type": None, "has_max_limit": False, "maximum_amount": None},
            {"id": 103, "title": "CA Tax", "tax_reporting_type": None, "has_max_limit": False, "maximum_amount": None},
            {"id": 104, "title": "California SDI - Employee", "tax_reporting_type": None, "has_max_limit": False, "maximum_amount": None},
        ]
        comp = MagicMock(
            pk=None,
            company="Ali",
            address="1234 Market St",
            city="San Francisco",
            state="CA",
            zip="94103",
            company_registration_number="12-3456789",
        )
        with patch("report.forms.year_end_tax.Deduction") as mock_ded:
            mock_ded.objects.filter.return_value.values.return_value = deduction_rows
            ctx = build_w2_w3_context(payslip_qs, company=comp, year=2026)

        row = ctx["w2_rows"][0]
        self.assertEqual(row["box_1_wages"], 195000.0)
        self.assertEqual(row["box_3_social_security_wages"], 184500.0)
        self.assertEqual(row["box_5_medicare_wages"], 200000.0)
        self.assertEqual(row["box_16_state_wages"], 195000.0)
        self.assertEqual(row["box_14_amount"], 2600.0)

    def test_tax_form_filler_resolves_bundled_fw2_and_fw3_when_static_forms_lacks_them(self):
        filler = TaxFormFiller()
        filler.forms_dir = str(Path("report/static/report/forms").resolve())
        filler.candidate_dirs = [
            "C:/nonexistent/forms_dir",
            str(Path("report/forms/templates").resolve()),
        ]
        self.assertTrue(Path(filler._resolve_form_path("fw2.pdf")).exists())
        self.assertTrue(Path(filler._resolve_form_path("fw3.pdf")).exists())

    def test_payroll_summary_tax_rates_and_phaseout_amounts(self):
        from datetime import date
        from pathlib import Path
        from django.template import Context, Template
        from django.template.loader import get_template
        from report.views.payroll_report import _build_payroll_summary_context, payroll_summary_pdf

        rf = RequestFactory()
        user = MagicMock(is_authenticated=True, is_active=True, is_superuser=True)
        user.has_perm.return_value = True

        emp1 = MagicMock(id=4, badge_id="PEP0004")
        emp1.get_full_name.return_value = "Alex Rivera"
        emp2 = MagicMock(id=5, badge_id="PEP0005")
        emp2.get_full_name.return_value = "Taylor Chen"

        ps1 = MagicMock(
            id=27,
            employee_id=emp1,
            basic_pay=25000.0,
            gross_pay=25000.0,
            deduction=3430.1,
            net_pay=21569.9,
            start_date=date(2026, 11, 30),
            end_date=date(2026, 11, 30),
            pay_head_data={
                "allowances": [],
                "federal_tax": 890.0,
                "tax_deductions": [
                    {"deduction_id": 3, "title": "Social Security", "amount": 1550.0, "employer_contribution_rate": 6.2, "employer_contribution_amount": 1550.0},
                    {"deduction_id": 5, "title": "Medicare", "amount": 362.5, "employer_contribution_rate": 1.45, "employer_contribution_amount": 362.5},
                    {"deduction_id": 6, "title": "CA Tax", "amount": 302.6, "employer_contribution_rate": 0.0, "employer_contribution_amount": 0.0},
                    {"deduction_id": 7, "title": "California SDI - Employee", "amount": 325.0, "employer_contribution_rate": 0.0, "employer_contribution_amount": 0.0},
                    {"deduction_id": 8, "title": "FUTA", "amount": 0.0, "employer_contribution_rate": 2.1, "employer_contribution_amount": 147.0},
                    {"deduction_id": 9, "title": "CA-UI", "amount": 0.0, "employer_contribution_rate": 3.4, "employer_contribution_amount": 238.0},
                    {"deduction_id": 10, "title": "CA ETT", "amount": 0.0, "employer_contribution_rate": 0.1, "employer_contribution_amount": 7.0},
                ],
            },
        )
        ps2 = MagicMock(
            id=28,
            employee_id=emp2,
            basic_pay=210000.0,
            gross_pay=210000.0,
            deduction=20000.0,
            net_pay=190000.0,
            start_date=date(2026, 11, 30),
            end_date=date(2026, 11, 30),
            pay_head_data={
                "allowances": [],
                "federal_tax": 4000.0,
                "tax_deductions": [
                    {"deduction_id": 3, "title": "Social Security", "amount": 11439.0, "employer_contribution_rate": 6.2, "employer_contribution_amount": 11439.0},
                    {"deduction_id": 5, "title": "Medicare", "amount": 3135.0, "employer_contribution_rate": 1.45, "employer_contribution_amount": 3045.0},
                    {"deduction_id": 6, "title": "CA Tax", "amount": 1700.0, "employer_contribution_rate": 0.0, "employer_contribution_amount": 0.0},
                    {"deduction_id": 7, "title": "California SDI - Employee", "amount": 2730.0, "employer_contribution_rate": 0.0, "employer_contribution_amount": 0.0},
                    {"deduction_id": 8, "title": "FUTA", "amount": 0.0, "employer_contribution_rate": 2.1, "employer_contribution_amount": 147.0},
                    {"deduction_id": 9, "title": "CA-UI", "amount": 0.0, "employer_contribution_rate": 3.4, "employer_contribution_amount": 238.0},
                    {"deduction_id": 10, "title": "CA ETT", "amount": 0.0, "employer_contribution_rate": 0.1, "employer_contribution_amount": 7.0},
                ],
            },
        )

        deduction_rows = [
            {"id": 3, "title": "Social Security", "rate": 6.2, "employer_rate": 6.2, "has_max_limit": True, "maximum_amount": 184500.0, "based_on": "gross_pay", "tax_reporting_type": "FICA_SS"},
            {"id": 5, "title": "Medicare", "rate": 1.45, "employer_rate": 1.45, "has_max_limit": False, "maximum_amount": None, "based_on": "gross_pay", "tax_reporting_type": "FICA_MED"},
            {"id": 6, "title": "CA Tax", "rate": 0.0, "employer_rate": 0.0, "has_max_limit": False, "maximum_amount": None, "based_on": "ca_state_tax", "tax_reporting_type": "CA_PIT"},
            {"id": 7, "title": "California SDI - Employee", "rate": 1.3, "employer_rate": 0.0, "has_max_limit": False, "maximum_amount": None, "based_on": "gross_pay", "tax_reporting_type": "CA_SDI"},
            {"id": 8, "title": "FUTA", "rate": 0.0, "employer_rate": 2.1, "has_max_limit": True, "maximum_amount": 7000.0, "based_on": "gross_pay", "tax_reporting_type": "FUTA"},
            {"id": 9, "title": "CA-UI", "rate": 0.0, "employer_rate": 3.4, "has_max_limit": True, "maximum_amount": 7000.0, "based_on": "gross_pay", "tax_reporting_type": "CA_UI"},
            {"id": 10, "title": "CA ETT", "rate": 0.0, "employer_rate": 0.1, "has_max_limit": True, "maximum_amount": 7000.0, "based_on": "gross_pay", "tax_reporting_type": "CA_ETT"},
        ]

        req = rf.get("/report/payroll-summary/")
        req.user = user
        req.session = MagicMock()
        req.session.get.return_value = None

        with patch("report.views.payroll_report._filtered_payslips_from_request", return_value=[ps1, ps2]), patch(
            "report.views.payroll_report._get_selected_company", return_value=MagicMock(company="Ali", company_registration_number="94-1234567", address="1234 Market St", city="SF", state="CA", zip="94103")
        ), patch("report.views.payroll_report.PayrollSettings") as mock_settings, patch(
            "report.forms.year_end_tax._company_employer_state_id", return_value="123-4567-8"
        ), patch("payroll.models.models.Deduction.objects.filter") as mock_ded_filter:
            mock_settings.objects.first.return_value = MagicMock(currency_symbol="$")
            mock_ded_filter.return_value.values.return_value = deduction_rows

            ctx = _build_payroll_summary_context(req)
            get_template("report/payroll_summary.html")
            raw_html = Path("report/templates/report/payroll_summary.html").read_text(encoding="utf-8")
            rendered_html = Template(
                raw_html.replace('{% extends "index.html" %}', "")
            ).render(Context(ctx))
            pdf_req = rf.get("/report/payroll-summary-pdf/")
            pdf_req.user = user
            pdf_req.session = req.session
            pdf_resp = payroll_summary_pdf(pdf_req)

        by_code = {r["code"]: r for r in ctx["tax_rate_phaseout_rows"]}
        self.assertEqual(by_code["FICA_SS"]["ee_rate_display"], "6.20%")
        self.assertEqual(by_code["FICA_SS"]["er_rate_display"], "6.20%")
        self.assertEqual(by_code["FICA_SS"]["cap_display"], "$184,500.00")
        self.assertEqual(by_code["FICA_SS"]["ytd_subject_wages"], 235000.0)
        self.assertEqual(by_code["FICA_SS"]["ytd_taxable_wages"], 209500.0)
        self.assertEqual(by_code["FICA_SS"]["phased_out_wages"], 25500.0)
        self.assertEqual(by_code["FICA_SS"]["remaining_cap"], 159500.0)

        self.assertEqual(by_code["FUTA"]["er_rate_display"], "2.10%")
        self.assertEqual(by_code["FUTA"]["cap_display"], "$7,000.00")
        self.assertEqual(by_code["FUTA"]["ytd_taxable_wages"], 14000.0)
        self.assertEqual(by_code["FUTA"]["phased_out_wages"], 221000.0)
        self.assertEqual(by_code["FUTA"]["remaining_cap"], 0.0)

        self.assertEqual(by_code["FICA_MED"]["addl_threshold_excess"], 10000.0)
        self.assertEqual(by_code["CA_UI"]["er_rate_display"], "3.40%")
        self.assertEqual(by_code["CA_ETT"]["er_rate_display"], "0.10%")
        self.assertEqual(by_code["CA_SDI"]["ee_rate_display"], "1.30%")

        emp_by_id = {r["employee_id"]: r for r in ctx["employee_phaseout_rows"]}
        self.assertEqual(emp_by_id[4]["u7_taxable"], 7000.0)
        self.assertEqual(emp_by_id[4]["u7_phased_out"], 18000.0)
        self.assertEqual(emp_by_id[4]["u7_remaining"], 0.0)
        self.assertEqual(emp_by_id[4]["u7_status"], "Capped")
        self.assertEqual(emp_by_id[4]["ss_remaining"], 159500.0)
        self.assertEqual(emp_by_id[4]["ss_status"], "Active")

        self.assertEqual(emp_by_id[5]["ss_taxable"], 184500.0)
        self.assertEqual(emp_by_id[5]["ss_phased_out"], 25500.0)
        self.assertEqual(emp_by_id[5]["ss_remaining"], 0.0)
        self.assertEqual(emp_by_id[5]["ss_status"], "Capped")

        self.assertIn("Tax Rates & Wage Base Phase-Out Schedule", rendered_html)
        self.assertNotIn("Back to Payroll Reports", rendered_html)
        self.assertIn("Download PDF", rendered_html)
        self.assertIn("$184,500.00", rendered_html)
        self.assertIn("$18,000.00", rendered_html)
        self.assertIn("$25,500.00", rendered_html)
        self.assertIn("$10,000.00", rendered_html)

        self.assertEqual(pdf_resp.status_code, 200)
        doc = fitz.open(stream=pdf_resp.content, filetype="pdf")
        pdf_text = "\n".join(page.get_text() for page in doc)
        doc.close()
        self.assertIn("Tax Rates & Wage Base Phase-Out Schedule", pdf_text)
        self.assertIn("Employee Wage Base Phase-Out Status", pdf_text)
        self.assertIn("6.20%", pdf_text)
        self.assertIn("2.10%", pdf_text)
        self.assertIn("3.40%", pdf_text)
        self.assertIn("$184,500.00", pdf_text)
        self.assertIn("$7,000.00", pdf_text)
        self.assertIn("$18,000.00", pdf_text)
        self.assertIn("$25,500.00", pdf_text)
        self.assertIn("$159,500.00", pdf_text)

    def test_breadcrumbs_resolve_slashless_payroll_report_url(self):
        from horilla_crumbs.context_processors import breadcrumbs

        rf = RequestFactory()
        session = {}
        req1 = rf.get("/report/payroll-report")
        req1.session = session

        with patch(
            "horilla_crumbs.context_processors.white_labelling_company",
            return_value={"white_label_company_name": "Horilla"},
        ), patch("horilla_crumbs.context_processors.Employee") as mock_emp, patch(
            "horilla_crumbs.context_processors.apps.is_installed", return_value=False
        ):
            mock_emp.objects.all.return_value = []
            breadcrumbs(req1)

            req2 = rf.get("/report/payroll-summary/")
            req2.session = session
            ctx = breadcrumbs(req2)

        by_name = {item["name"]: item for item in ctx["breadcrumbs"]}
        self.assertTrue(by_name["payroll-report"]["found"])
        self.assertTrue(by_name["payroll-report"]["url"].endswith("/report/payroll-report"))
        self.assertTrue(by_name["payroll-summary"]["found"])
