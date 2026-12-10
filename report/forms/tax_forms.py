
import os
import logging
import fitz  # PyMuPDF
from django.conf import settings

logger = logging.getLogger(__name__)

class TaxFormFiller:
    """
    Handles filling of PDF tax forms using PyMuPDF.
    """
    
    FORM_MAPPINGS = {
        "941": {
            # Form 941 (Rev. March 2026) - UPDATED FOR MARCH 2026 DRAFT (XFA Mapping)
            "employer_ein_part1": "topmostSubform[0].Page1[0].Header[0].EntityArea[0].f1_1[0]",
            "employer_ein_part2": "topmostSubform[0].Page1[0].Header[0].EntityArea[0].f1_2[0]",
            "employer_name": "topmostSubform[0].Page1[0].Header[0].EntityArea[0].f1_3[0]",
            "employer_trade_name": "topmostSubform[0].Page1[0].Header[0].EntityArea[0].f1_4[0]",
            
            # Address Mapping Corrected for March 2026 Draft
            "employer_address_number": "topmostSubform[0].Page1[0].Header[0].EntityArea[0].f1_5[0]",
            "employer_address_street": "topmostSubform[0].Page1[0].Header[0].EntityArea[0].f1_6[0]",
            "employer_address_suite": "topmostSubform[0].Page1[0].Header[0].EntityArea[0].f1_7[0]",
            "employer_city": "topmostSubform[0].Page1[0].Header[0].EntityArea[0].f1_8[0]",
            "employer_state": "topmostSubform[0].Page1[0].Header[0].EntityArea[0].f1_9[0]",
            "employer_zip": "topmostSubform[0].Page1[0].Header[0].EntityArea[0].f1_10[0]",
            "foreign_country": "topmostSubform[0].Page1[0].Header[0].EntityArea[0].f1_11[0]",
            
            # Quarter Checkboxes (c1_1[0-3])
            "quarter_1": "topmostSubform[0].Page1[0].Header[0].ReportForQuarter[0].c1_1[0]",
            "quarter_2": "topmostSubform[0].Page1[0].Header[0].ReportForQuarter[0].c1_1[1]",
            "quarter_3": "topmostSubform[0].Page1[0].Header[0].ReportForQuarter[0].c1_1[2]",
            "quarter_4": "topmostSubform[0].Page1[0].Header[0].ReportForQuarter[0].c1_1[3]",

            # Line 1: Number of employees (Single field)
            "employee_count": "topmostSubform[0].Page1[0].f1_12[0]",
            
            # Line 2: Wages (Uses f1_13/f1_14 - split into dollars and cents)
            "total_wages_dollars": "topmostSubform[0].Page1[0].f1_13[0]",
            "total_wages_cents": "topmostSubform[0].Page1[0].f1_14[0]",
            
            # Line 3: FIT (Uses f1_15/f1_16)
            "federal_income_tax_dollars": "topmostSubform[0].Page1[0].f1_15[0]",
            "federal_income_tax_cents": "topmostSubform[0].Page1[0].f1_16[0]",
            
            # Line 5a: SS Wages (Col 1: f1_17/18, Col 2: f1_19/20)
            "taxable_social_security_wages_dollars": "topmostSubform[0].Page1[0].f1_17[0]",
            "taxable_social_security_wages_cents": "topmostSubform[0].Page1[0].f1_18[0]",
            "taxable_social_security_tax_dollars": "topmostSubform[0].Page1[0].f1_19[0]",
            "taxable_social_security_tax_cents": "topmostSubform[0].Page1[0].f1_20[0]",
            
            # Line 5c: Medicare (Col 1: f1_25/26, Col 2: f1_27/28)
            "taxable_medicare_wages_dollars": "topmostSubform[0].Page1[0].f1_25[0]",
            "taxable_medicare_wages_cents": "topmostSubform[0].Page1[0].f1_26[0]",
            "taxable_medicare_tax_dollars": "topmostSubform[0].Page1[0].f1_27[0]",
            "taxable_medicare_tax_cents": "topmostSubform[0].Page1[0].f1_28[0]",
            
            # Line 5e: Total SS and Medicare Tax (f1_33/34)
            "total_social_security_and_medicare_tax_dollars": "topmostSubform[0].Page1[0].f1_33[0]",
            "total_social_security_and_medicare_tax_cents": "topmostSubform[0].Page1[0].f1_34[0]",
            
            # Line 6: Total Taxes (f1_37/38)
            "total_taxes_before_adjustments_dollars": "topmostSubform[0].Page1[0].f1_37[0]",
            "total_taxes_before_adjustments_cents": "topmostSubform[0].Page1[0].f1_38[0]",

            # Line 10: Total taxes after adjustments (f1_45/46)
            "total_taxes_after_adjustments_dollars": "topmostSubform[0].Page1[0].f1_45[0]",
            "total_taxes_after_adjustments_cents": "topmostSubform[0].Page1[0].f1_46[0]",

            # Line 12: Total taxes after adjustments and credits (f1_49/50)
            "total_taxes_after_credits_dollars": "topmostSubform[0].Page1[0].f1_49[0]",
            "total_taxes_after_credits_cents": "topmostSubform[0].Page1[0].f1_50[0]",

            # Line 13: Total Deposits (f1_51/52)
            "total_deposits_dollars": "topmostSubform[0].Page1[0].f1_51[0]",
            "total_deposits_cents": "topmostSubform[0].Page1[0].f1_52[0]",

            # Line 14: Balance Due (f1_53/54)
            "balance_due_dollars": "topmostSubform[0].Page1[0].f1_53[0]",
            "balance_due_cents": "topmostSubform[0].Page1[0].f1_54[0]",

            # Page 2 Header Continuation
            "employer_name_page2": "topmostSubform[0].Page2[0].Name_ReadOrder[0].f1_3[0]",
            "employer_ein_page2_part1": "topmostSubform[0].Page2[0].EIN_Number[0].f1_1[0]",
            "employer_ein_page2_part2": "topmostSubform[0].Page2[0].EIN_Number[0].f1_2[0]",

            # Part 2: Deposit Schedule
            "deposit_schedule_line12_less_2500": "topmostSubform[0].Page2[0].c2_1[0]",
            "deposit_schedule_monthly": "topmostSubform[0].Page2[0].c2_1[1]",
            "deposit_schedule_semiweekly": "topmostSubform[0].Page2[0].c2_1[2]",
            "month_1_tax_liability_dollars": "topmostSubform[0].Page2[0].f2_1[0]",
            "month_1_tax_liability_cents": "topmostSubform[0].Page2[0].f2_2[0]",
            "month_2_tax_liability_dollars": "topmostSubform[0].Page2[0].f2_3[0]",
            "month_2_tax_liability_cents": "topmostSubform[0].Page2[0].f2_4[0]",
            "month_3_tax_liability_dollars": "topmostSubform[0].Page2[0].f2_5[0]",
            "month_3_tax_liability_cents": "topmostSubform[0].Page2[0].f2_6[0]",
            "quarter_total_tax_liability_dollars": "topmostSubform[0].Page2[0].f2_7[0]",
            "quarter_total_tax_liability_cents": "topmostSubform[0].Page2[0].f2_8[0]",

            # Part 3: About Your Business
            "business_closed_or_stopped_paying_wages": "topmostSubform[0].Page2[0].c2_2[0]",
            "final_date_wages_paid": "topmostSubform[0].Page2[0].f2_9[0]",
            "seasonal_employer": "topmostSubform[0].Page2[0].c2_3[0]",

            # Part 4: Third-Party Designee
            "third_party_designee_yes": "topmostSubform[0].Page2[0].c2_4[0]",
            "third_party_designee_name": "topmostSubform[0].Page2[0].f2_10[0]",
            "third_party_designee_phone": "topmostSubform[0].Page2[0].f2_11[0]",
            "third_party_designee_pin": "topmostSubform[0].Page2[0].f2_12[0]",
            "third_party_designee_no": "topmostSubform[0].Page2[0].c2_4[1]",

            # Part 5: Signature / Paid Preparer
            "signer_name": "topmostSubform[0].Page2[0].f2_13[0]",
            "signer_title": "topmostSubform[0].Page2[0].f2_14[0]",
            "signer_daytime_phone": "topmostSubform[0].Page2[0].f2_15[0]",
            "paid_preparer_self_employed": "topmostSubform[0].Page2[0].c2_5[0]",
            "paid_preparer_name": "topmostSubform[0].Page2[0].f2_16[0]",
            "paid_preparer_ptin": "topmostSubform[0].Page2[0].f2_17[0]",
            "paid_preparer_firm_name": "topmostSubform[0].Page2[0].f2_18[0]",
            "paid_preparer_ein": "topmostSubform[0].Page2[0].f2_19[0]",
            "paid_preparer_address": "topmostSubform[0].Page2[0].f2_20[0]",
            "paid_preparer_phone": "topmostSubform[0].Page2[0].f2_21[0]",
            "paid_preparer_city": "topmostSubform[0].Page2[0].f2_22[0]",
            "paid_preparer_state": "topmostSubform[0].Page2[0].f2_23[0]",
            "paid_preparer_zip": "topmostSubform[0].Page2[0].f2_24[0]",

            # --- Form 941-V (Payment Voucher) ---
            "voucher_ein_part1": "topmostSubform[0].Page3[0].EIN_Number[0].f1_1[0]",
            "voucher_ein_part2": "topmostSubform[0].Page3[0].EIN_Number[0].f1_2[0]",
            "voucher_amount_dollars": "topmostSubform[0].Page3[0].f4_2[0]",
            "voucher_amount_cents": "topmostSubform[0].Page3[0].f4_3[0]",
            "voucher_q1": "topmostSubform[0].Page3[0].Line3_ReadOrder[0].c4_1[0]",
            "voucher_q2": "topmostSubform[0].Page3[0].Line3_ReadOrder[0].c4_1[1]",
            "voucher_q3": "topmostSubform[0].Page3[0].Line3_ReadOrder[0].c4_1[2]",
            "voucher_q4": "topmostSubform[0].Page3[0].Line3_ReadOrder[0].c4_1[3]",
            "voucher_business_name": "topmostSubform[0].Page3[0].f1_3[0]",
            "voucher_address": "topmostSubform[0].Page3[0].f4_5[0]",
            "voucher_city_state_zip": "topmostSubform[0].Page3[0].f4_6[0]",
        },
        "940": {
            # Form 940 (2025) - Verified XFA paths against deployed f940.pdf
            "employer_ein_part1": "topmostSubform[0].Page1[0].EntityArea[0].f1_1[0]",
            "employer_ein_part2": "topmostSubform[0].Page1[0].EntityArea[0].f1_2[0]",
            "employer_name": "topmostSubform[0].Page1[0].EntityArea[0].f1_3[0]",
            "employer_trade_name": "topmostSubform[0].Page1[0].EntityArea[0].f1_4[0]",
            "employer_address": "topmostSubform[0].Page1[0].EntityArea[0].f1_5[0]",
            "employer_city": "topmostSubform[0].Page1[0].EntityArea[0].f1_6[0]",
            "employer_state": "topmostSubform[0].Page1[0].EntityArea[0].f1_7[0]",
            "employer_zip": "topmostSubform[0].Page1[0].EntityArea[0].f1_8[0]",

            # Line 3: Total payments to all employees (f1_14/15)
            "total_wages_dollars": "topmostSubform[0].Page1[0].f1_14[0]",
            "total_wages_cents": "topmostSubform[0].Page1[0].f1_15[0]",

            # Line 7: Total taxable FUTA wages (f1_22/23)
            "total_futa_wages_dollars": "topmostSubform[0].Page1[0].f1_22[0]",
            "total_futa_wages_cents": "topmostSubform[0].Page1[0].f1_23[0]",

            # Line 8: FUTA tax before adjustments (f1_24/25)
            "futa_liability_dollars": "topmostSubform[0].Page1[0].f1_24[0]",
            "futa_liability_cents": "topmostSubform[0].Page1[0].f1_25[0]",

            # Line 12: Total FUTA tax after adjustments (f1_32/33)
            "futa_liability_total_dollars": "topmostSubform[0].Page1[0].f1_32[0]",
            "futa_liability_total_cents": "topmostSubform[0].Page1[0].f1_33[0]",

            # Line 14: Balance due (f1_36/37)
            "futa_balance_due_dollars": "topmostSubform[0].Page1[0].f1_36[0]",
            "futa_balance_due_cents": "topmostSubform[0].Page1[0].f1_37[0]",
        },
        "DE9": {
            # CA DE 9 (Rev. 1 (1-12))
            "quarter_ended": "Quarter Ended Date",
            "due_date": "Due Date",
            "delinquent_date": "Deliquent Date",
            "year": "Year",
            "quarter": "Quarter",
            "employer_account_number": "Employer Account No",
            "employer_ein": "FEIN",

            # Item C: Total Subject Wages
            "total_wages": "Total Subject Wages", 
            
            # Item D: UI
            "ui_rate": "D1",
            "ui_wages": "D2",
            "ui_tax": "D3",
            
            # Item E: ETT
            "ett_rate": "E1",
            "ett_tax": "E2",
            
            # Item F: SDI
            "sdi_rate": "F1",
            "sdi_wages": "F2",
            "sdi_tax": "F3",

            # Item G: California PIT Withheld
            "pit_withheld": "PIT Withheld",
            
            # Item H: Subtotal
            "subtotal": "Subtotal",

            # Item I: Less
            "less": "Less",

            # Item J: Total Taxes Due
            "total_taxes_due": "Total",

            # Signature Fields
            "signer_title": "Title",
            "signer_daytime_phone": "Phone Number",
            "date_signed": "Date5",
        },
        "DE9C": {
             # CA DE 9C (Continuation)
             "employer_name": "Business Name",
             "employer_account_number": "Employer Account No",
             "quarter_ended": "Quarter Ended", 
             "year": "Year",
             "date_signed": "Date5",

             # Employee rows (template inconsistency: row 0 has no numeric suffix)
             "ssn_0": "SSN",
             "first_name_0": "First Name",
             "mi_0": "MI",
             "last_name_0": "Last Name",
             "total_subject_wages_0": "Total Subject Wages",
             "pit_wages_0": "PIT Wages",
             "pit_withheld_0": "PIT Withheld",

             # Rows 1-6 use numeric suffixes in field names
             "ssn_1": "SSN1",
             "first_name_1": "First Name1",
             "mi_1": "MI1",
             "last_name_1": "Last Name1",
             "total_subject_wages_1": "Total Subject Wages1",
             "pit_wages_1": "PIT Wages1",
             "pit_withheld_1": "PIT Withheld1",

             "ssn_2": "SSN2",
             "first_name_2": "First Name2",
             "mi_2": "MI2",
             "last_name_2": "Last Name2",
             "total_subject_wages_2": "Total Subject Wages2",
             "pit_wages_2": "PIT Wages2",
             "pit_withheld_2": "PIT Withheld2",

             "ssn_3": "SSN3",
             "first_name_3": "First Name3",
             "mi_3": "MI3",
             "last_name_3": "Last Name3",
             "total_subject_wages_3": "Total Subject Wages3",
             "pit_wages_3": "PIT Wages3",
             "pit_withheld_3": "PIT Withheld3",

             "ssn_4": "SSN4",
             "first_name_4": "First Name4",
             "mi_4": "MI4",
             "last_name_4": "Last Name4",
             "total_subject_wages_4": "Total Subject Wages4",
             "pit_wages_4": "PIT Wages4",
             "pit_withheld_4": "PIT Withheld4",

             "ssn_5": "SSN5",
             "first_name_5": "First Name5",
             "mi_5": "MI5",
             "last_name_5": "Last Name5",
             "total_subject_wages_5": "Total Subject Wages5",
             "pit_wages_5": "PIT Wages5",
             "pit_withheld_5": "PIT Withheld5",

             "ssn_6": "SSN6",
             "first_name_6": "First Name6",
             "mi_6": "MI6",
             "last_name_6": "Last Name6",
             "total_subject_wages_6": "Total Subject Wages6",
             "pit_wages_6": "PIT Wages6",
             "pit_withheld_6": "PIT Withheld6",

             # Footer totals
             "total_subject_wages_this_page": "Total Subject Wages This Page",
             "total_pit_wages_this_page": "Total PIT Wages This Page",
             "total_pit_withheld_this_page": "Total PIT Withheld This Page",
             "grand_total_subject_wages": "Grand Total Subject Wages",
             "grand_total_pit_wages": "Grand Total PIT Wages",
             "grand_total_pit_withheld": "Grand Total PIT Withheld",
         },
        "W2": {
            # IRS Form W-2 (fw2.pdf): populate Top slot across CopyA, Copy1, CopyB, CopyC, Copy2, CopyD
            "employee_ssn": tuple(
                f"topmostSubform[0].{copy}[0].{copy}_Top[0].BoxA_ReadOrder[0].{prefix}_01[0]"
                for copy, prefix in [
                    ("CopyA", "f1"), ("Copy1", "f2"), ("CopyB", "f2"),
                    ("CopyC", "f2"), ("Copy2", "f2"), ("CopyD", "f2"),
                ]
            ),
            "employer_ein": tuple(
                f"topmostSubform[0].{copy}[0].{copy}_Top[0].Col_Left[0].{prefix}_02[0]"
                for copy, prefix in [
                    ("CopyA", "f1"), ("Copy1", "f2"), ("CopyB", "f2"),
                    ("CopyC", "f2"), ("Copy2", "f2"), ("CopyD", "f2"),
                ]
            ),
            "employer_name_address": tuple(
                f"topmostSubform[0].{copy}[0].{copy}_Top[0].Col_Left[0].{prefix}_03[0]"
                for copy, prefix in [
                    ("CopyA", "f1"), ("Copy1", "f2"), ("CopyB", "f2"),
                    ("CopyC", "f2"), ("Copy2", "f2"), ("CopyD", "f2"),
                ]
            ),
            "employee_first_name": tuple(
                f"topmostSubform[0].{copy}[0].{copy}_Top[0].Col_Left[0].FirstName_ReadOrder[0].{prefix}_05[0]"
                for copy, prefix in [
                    ("CopyA", "f1"), ("Copy1", "f2"), ("CopyB", "f2"),
                    ("CopyC", "f2"), ("Copy2", "f2"), ("CopyD", "f2"),
                ]
            ),
            "employee_last_name": tuple(
                f"topmostSubform[0].{copy}[0].{copy}_Top[0].Col_Left[0].LastName_ReadOrder[0].{prefix}_06[0]"
                for copy, prefix in [
                    ("CopyA", "f1"), ("Copy1", "f2"), ("CopyB", "f2"),
                    ("CopyC", "f2"), ("Copy2", "f2"), ("CopyD", "f2"),
                ]
            ),
            "employee_address_full": tuple(
                f"topmostSubform[0].{copy}[0].{copy}_Top[0].Col_Left[0].{prefix}_08[0]"
                for copy, prefix in [
                    ("CopyA", "f1"), ("Copy1", "f2"), ("CopyB", "f2"),
                    ("CopyC", "f2"), ("Copy2", "f2"), ("CopyD", "f2"),
                ]
            ),
            "box_1_wages": tuple(
                f"topmostSubform[0].{copy}[0].{copy}_Top[0].Col_Right[0].Box1_ReadOrder[0].{prefix}_09[0]"
                for copy, prefix in [
                    ("CopyA", "f1"), ("Copy1", "f2"), ("CopyB", "f2"),
                    ("CopyC", "f2"), ("Copy2", "f2"), ("CopyD", "f2"),
                ]
            ),
            "box_2_federal_income_tax": tuple(
                f"topmostSubform[0].{copy}[0].{copy}_Top[0].Col_Right[0].{prefix}_10[0]"
                for copy, prefix in [
                    ("CopyA", "f1"), ("Copy1", "f2"), ("CopyB", "f2"),
                    ("CopyC", "f2"), ("Copy2", "f2"), ("CopyD", "f2"),
                ]
            ),
            "box_3_social_security_wages": tuple(
                f"topmostSubform[0].{copy}[0].{copy}_Top[0].Col_Right[0].Box3_ReadOrder[0].{prefix}_11[0]"
                for copy, prefix in [
                    ("CopyA", "f1"), ("Copy1", "f2"), ("CopyB", "f2"),
                    ("CopyC", "f2"), ("Copy2", "f2"), ("CopyD", "f2"),
                ]
            ),
            "box_4_social_security_tax": tuple(
                f"topmostSubform[0].{copy}[0].{copy}_Top[0].Col_Right[0].{prefix}_12[0]"
                for copy, prefix in [
                    ("CopyA", "f1"), ("Copy1", "f2"), ("CopyB", "f2"),
                    ("CopyC", "f2"), ("Copy2", "f2"), ("CopyD", "f2"),
                ]
            ),
            "box_5_medicare_wages": tuple(
                f"topmostSubform[0].{copy}[0].{copy}_Top[0].Col_Right[0].Box5_ReadOrder[0].{prefix}_13[0]"
                for copy, prefix in [
                    ("CopyA", "f1"), ("Copy1", "f2"), ("CopyB", "f2"),
                    ("CopyC", "f2"), ("Copy2", "f2"), ("CopyD", "f2"),
                ]
            ),
            "box_6_medicare_tax": tuple(
                f"topmostSubform[0].{copy}[0].{copy}_Top[0].Col_Right[0].{prefix}_14[0]"
                for copy, prefix in [
                    ("CopyA", "f1"), ("Copy1", "f2"), ("CopyB", "f2"),
                    ("CopyC", "f2"), ("Copy2", "f2"), ("CopyD", "f2"),
                ]
            ),
            "box_14_text": tuple(
                f"topmostSubform[0].{copy}[0].{copy}_Top[0].Col_Right[0].{prefix}_28[0]"
                for copy, prefix in [
                    ("CopyA", "f1"), ("Copy1", "f2"), ("CopyB", "f2"),
                    ("CopyC", "f2"), ("Copy2", "f2"), ("CopyD", "f2"),
                ]
            ),
            "state_code": tuple(
                f"topmostSubform[0].{copy}[0].{copy}_Top[0].Boxes15_ReadOrder[0].Box15_ReadOrder[0].{prefix}_31[0]"
                for copy, prefix in [
                    ("CopyA", "f1"), ("Copy1", "f2"), ("CopyB", "f2"),
                    ("CopyC", "f2"), ("Copy2", "f2"), ("CopyD", "f2"),
                ]
            ),
            "employer_state_id": tuple(
                f"topmostSubform[0].{copy}[0].{copy}_Top[0].Boxes15_ReadOrder[0].{prefix}_32[0]"
                for copy, prefix in [
                    ("CopyA", "f1"), ("Copy1", "f2"), ("CopyB", "f2"),
                    ("CopyC", "f2"), ("Copy2", "f2"), ("CopyD", "f2"),
                ]
            ),
            "box_16_state_wages": tuple(
                f"topmostSubform[0].{copy}[0].{copy}_Top[0].Box16_ReadOrder[0].{prefix}_35[0]"
                for copy, prefix in [
                    ("CopyA", "f1"), ("Copy1", "f2"), ("CopyB", "f2"),
                    ("CopyC", "f2"), ("Copy2", "f2"), ("CopyD", "f2"),
                ]
            ),
            "box_17_state_income_tax": tuple(
                f"topmostSubform[0].{copy}[0].{copy}_Top[0].Box17_ReadOrder[0].{prefix}_37[0]"
                for copy, prefix in [
                    ("CopyA", "f1"), ("Copy1", "f2"), ("CopyB", "f2"),
                    ("CopyC", "f2"), ("Copy2", "f2"), ("CopyD", "f2"),
                ]
            ),
        },
        "W3": {
            # Official IRS Form W-3 (fw3.pdf, Page 2)
            "kind_of_payer_941": "topmostSubform[0].Page1[0].bKind_ReadOrder[0].b941[0].c1_1[0]",
            "kind_of_employer_none": "topmostSubform[0].Page1[0].bKindOfEmployer_ReadOrder[0].EmployerCheckboxes[0].None[0].c1_2[0]",
            "employee_count": "topmostSubform[0].Page1[0].BoxesC-H[0].f1_02[0]",
            "employer_ein": "topmostSubform[0].Page1[0].BoxesC-H[0].f1_04[0]",
            "employer_name": "topmostSubform[0].Page1[0].BoxesC-H[0].f1_05[0]",
            "employer_address_full": "topmostSubform[0].Page1[0].BoxesC-H[0].f1_06[0]",
            "box_1_wages": "topmostSubform[0].Page1[0].Boxes1-14[0].f1_08[0]",
            "box_2_federal_income_tax": "topmostSubform[0].Page1[0].Boxes1-14[0].f1_09[0]",
            "box_3_social_security_wages": "topmostSubform[0].Page1[0].Boxes1-14[0].f1_10[0]",
            "box_4_social_security_tax": "topmostSubform[0].Page1[0].Boxes1-14[0].f1_11[0]",
            "box_5_medicare_wages": "topmostSubform[0].Page1[0].Boxes1-14[0].f1_12[0]",
            "box_6_medicare_tax": "topmostSubform[0].Page1[0].Boxes1-14[0].f1_13[0]",
            "state_code": "topmostSubform[0].Page1[0].f1_23[0]",
            "employer_state_id": "topmostSubform[0].Page1[0].f1_24[0]",
            "box_16_state_wages": "topmostSubform[0].Page1[0].f1_25[0]",
            "box_17_state_income_tax": "topmostSubform[0].Page1[0].f1_26[0]",
            "employer_contact_person": "topmostSubform[0].Page1[0].f1_29[0]",
            "employer_phone": "topmostSubform[0].Page1[0].f1_30[0]",
            "employer_email": "topmostSubform[0].Page1[0].f1_32[0]",
        }
    }

    def __init__(self, forms_dir=None):
        self.forms_dir = None
        
        # Candidate paths to check
        candidates = []
        if forms_dir:
            candidates.append(forms_dir)
        else:
            # 1. Check mapped path from settings (Standard Django structure)
            path_via_settings = os.path.join(settings.BASE_DIR, "report", "static", "report", "forms")
            candidates.append(path_via_settings)

            # 2. Check explicit Docker internal path
            candidates.append("/app/report/static/report/forms")

            # 3. Check for specific common dev paths
            candidates.append("/app/staticfiles/report/forms")

            # 4. Bundled repo templates outside any /report/static/report/forms bind mount
            candidates.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates"))
            candidates.append(os.path.join(settings.BASE_DIR, "report", "forms", "templates"))

        self.candidate_dirs = list(dict.fromkeys(candidates))
        logger.info(f"[TaxFormFiller] Initializing. Checking paths: {self.candidate_dirs}")

        for path in self.candidate_dirs:
            if os.path.exists(path):
                template_names = [
                    self.get_template_filename(form_type)
                    for form_type in self.FORM_MAPPINGS
                ]
                if any(os.path.exists(os.path.join(path, name)) for name in template_names):
                    self.forms_dir = path
                    logger.info(f"[TaxFormFiller] Found valid templates at: {path}")
                    break

        if not self.forms_dir:
            logger.error("[TaxFormFiller] No valid template directory found in candidates.")
            self.forms_dir = self.candidate_dirs[0]

    @classmethod
    def get_template_filename(cls, form_type):
        return f"f{str(form_type).lower()}.pdf"

    def _resolve_form_path(self, filename):
        search_dirs = [self.forms_dir] if self.forms_dir else []
        for path in getattr(self, "candidate_dirs", []):
            if path not in search_dirs:
                search_dirs.append(path)
        for directory in search_dirs:
            candidate = os.path.join(directory, filename)
            if os.path.exists(candidate):
                return candidate
        return os.path.join(self.forms_dir, filename)

    _YEAR_END_MONETARY_KEYS = (
        "box_1_wages",
        "box_2_federal_income_tax",
        "box_3_social_security_wages",
        "box_4_social_security_tax",
        "box_5_medicare_wages",
        "box_6_medicare_tax",
        "box_16_state_wages",
        "box_17_state_income_tax",
    )

    @staticmethod
    def _join_address(name, street, city, state, postal_code):
        city_state = ", ".join(part for part in [str(city or "").strip(), str(state or "").strip()] if part)
        tail = " ".join(part for part in [city_state, str(postal_code or "").strip()] if part)
        lines = [str(line or "").strip() for line in [name, street, tail] if str(line or "").strip()]
        return "\n".join(lines)

    @classmethod
    def _format_monetary_fields(cls, prepared):
        for key in cls._YEAR_END_MONETARY_KEYS:
            if key in prepared and prepared[key] not in (None, ""):
                try:
                    prepared[key] = f"{float(prepared[key]):.2f}"
                except (TypeError, ValueError):
                    pass

    @classmethod
    def _prepare_w2_data(cls, data):
        prepared = dict(data or {})

        if "employer_name_address" not in prepared:
            prepared["employer_name_address"] = cls._join_address(
                prepared.get("employer_name"),
                prepared.get("employer_address"),
                prepared.get("employer_city"),
                prepared.get("employer_state"),
                prepared.get("employer_zip"),
            )

        if "employee_address_full" not in prepared:
            prepared["employee_address_full"] = cls._join_address(
                None,
                prepared.get("employee_address"),
                prepared.get("employee_city"),
                prepared.get("employee_state"),
                prepared.get("employee_zip"),
            )

        if "box_14_text" not in prepared:
            label = str(prepared.get("box_14_label") or "CASDI").strip()
            try:
                amt = float(prepared.get("box_14_amount") or 0)
            except (TypeError, ValueError):
                amt = 0.0
            prepared["box_14_text"] = f"{label} {amt:.2f}" if amt > 0 else ""

        cls._format_monetary_fields(prepared)
        return prepared

    @classmethod
    def _prepare_w3_data(cls, data):
        prepared = dict(data or {})

        if "employer_address_full" not in prepared:
            prepared["employer_address_full"] = cls._join_address(
                None,
                prepared.get("employer_address"),
                prepared.get("employer_city"),
                prepared.get("employer_state"),
                prepared.get("employer_zip"),
            )

        prepared.setdefault("kind_of_payer_941", True)
        prepared.setdefault("kind_of_employer_none", True)
        cls._format_monetary_fields(prepared)
        return prepared

    def fill_form(self, form_type, data):
        """
        Fills a PDF form of the specified type with the provided data.
        """
        if not self.forms_dir:
             raise FileNotFoundError("[TaxFormFiller] Template directory not configured.")

        filename = self.get_template_filename(form_type)
        form_path = self._resolve_form_path(filename)
        
        if not os.path.exists(form_path):
            logger.error(f"[TaxFormFiller] Template file missing: {form_path}")
            raise FileNotFoundError(f"Template for Form {form_type} not found at {form_path}")

        try:
            doc = fitz.open(form_path)
            mapping = self.FORM_MAPPINGS.get(form_type, {})
            if form_type == "W2":
                data = self._prepare_w2_data(data)
            elif form_type == "W3":
                data = self._prepare_w3_data(data)
            
            # Helper for DE9 amount formatting
            def format_de9_amount(val):
                """
                Formats a float/dec for DE9 single-box amount fields.
                Uses literal decimal and NO padding.
                """
                try:
                    return f"{float(val):.2f}"
                except:
                    return ""

            filled_fields = 0
            
            for page in doc:
                widgets = page.widgets()
                if not widgets: continue
                
                for widget in widgets:
                    field_name = widget.field_name
                    val_to_set = None

                    # Strategy 1: Direct Match
                    if field_name in data:
                        val_to_set = data[field_name]

                    # Strategy 2: Mapping Match
                    if val_to_set is None:
                        for internal_key, pdf_key in mapping.items():
                            matches = (
                                field_name in pdf_key
                                if isinstance(pdf_key, (list, tuple, set))
                                else pdf_key == field_name
                            )
                            if matches and internal_key in data:
                                val_to_set = data[internal_key]
                                break
                    
                    # Apply Formatting and Alignment for DE9
                    if val_to_set is not None and form_type == "DE9":
                        # Amount fields that need decimal formatting
                        if any(field_name == mapping.get(k) for k in ["total_wages", "ui_tax", "ett_tax", "sdi_tax", "pit_withheld", "subtotal", "less", "total_taxes_due"]):
                            val_to_set = format_de9_amount(val_to_set)
                            # Force Right Alignment (Quadding = 2)
                            doc.xref_set_key(widget.xref, "Q", "2")
                        # Taxable Wages (D2, F2) - Whole Dollars, adding .00
                        elif field_name in ["D2", "F2"]:
                            try:
                                raw_val = str(val_to_set).strip()
                                val_to_set = f"{str(int(float(raw_val)))}.00"
                                # Force Right Alignment (Quadding = 2)
                                doc.xref_set_key(widget.xref, "Q", "2")
                            except:
                                val_to_set = ""

                    if val_to_set is not None:
                        if widget.field_type == fitz.PDF_WIDGET_TYPE_CHECKBOX:
                            is_checked = (
                                val_to_set is True
                                or str(val_to_set).strip().lower() in {"1", "true", "yes", "on", "y"}
                            )
                            widget.field_value = (widget.on_state() or "Yes") if is_checked else "Off"
                        else:
                            widget.field_value = str(val_to_set)
                        widget.update()
                        filled_fields += 1
            
            logger.info(f"[TaxFormFiller] Successfully filled {filled_fields} fields for {form_type}")
            return doc.write()
            
        except Exception as e:
            logger.exception(f"[TaxFormFiller] detailed error filling form {form_type}: {e}")
            raise
