from django.apps import apps
from django.urls import path

from report.views import (
    asset_report,
    attendance_report,
    employee_report,
    leave_report,
    payroll_report,
    pms_report,
    recruitment_report,
)

urlpatterns = [
    path("employee-report", employee_report.employee_report, name="employee-report"),
    path("employee-pivot", employee_report.employee_pivot, name="employee-pivot"),
]


if apps.is_installed("recruitment"):
    urlpatterns.extend(
        [
            path(
                "recruitment-report",
                recruitment_report.recruitment_report,
                name="recruitment-report",
            ),
            path(
                "recruitment-pivot",
                recruitment_report.recruitment_pivot,
                name="recruitment-pivot",
            ),
        ]
    )

if apps.is_installed("attendance"):
    urlpatterns.extend(
        [
            path(
                "attendance-report",
                attendance_report.attendance_report,
                name="attendance-report",
            ),
            path(
                "attendance-pivot",
                attendance_report.attendance_pivot,
                name="attendance-pivot",
            ),
        ]
    )

if apps.is_installed("leave"):
    urlpatterns.extend(
        [
            path("leave-report", leave_report.leave_report, name="leave-report"),
            path("leave-pivot", leave_report.leave_pivot, name="leave-pivot"),
        ]
    )

if apps.is_installed("payroll"):
    from report.views.ca_annual_worksheet import ca_annual_worksheet
    from report.views.ca_de9c_reconciliation import ca_de9c_reconciliation
    from report.views.ca_filing_profile import ca_filing_profile
    from report.views.ca_quarterly_worksheet import ca_quarterly_worksheet
    from report.views.ca_reviewed_reports import ca_reviewed_report_confirmations, ca_reviewed_reports

    urlpatterns.extend(
        [
            path(
                "payroll-report", payroll_report.payroll_report, name="payroll-report"
            ),
            path("payroll-pivot", payroll_report.payroll_pivot, name="payroll-pivot"),
            path("payroll-summary/", payroll_report.payroll_summary, name="payroll-summary"),
            path("payroll-summary-pdf/", payroll_report.payroll_summary_pdf, name="payroll-summary-pdf"),
            path("ca-quarterly-worksheet/", ca_quarterly_worksheet, name="ca-quarterly-worksheet"),
            path("ca-annual-worksheet/", ca_annual_worksheet, name="ca-annual-worksheet"),
            path("ca-de9c-reconciliation/", ca_de9c_reconciliation, name="ca-de9c-reconciliation"),
            path("ca-filing-profile/", ca_filing_profile, name="ca-filing-profile"),
            path("ca-reviewed-reports/", ca_reviewed_reports, name="ca-reviewed-reports"),
            path("ca-reviewed-reports/<int:report_id>/csv/", ca_reviewed_reports, name="download-ca-reviewed-report"),
            path("ca-reviewed-reports/<int:report_id>/confirmations/", ca_reviewed_report_confirmations, name="ca-reviewed-report-confirmations"),
            path(
                "download-tax-forms", 
                payroll_report.download_tax_forms, 
                name="download-tax-forms"
            ),
            path(
                "preview-tax-form",
                payroll_report.preview_tax_form,
                name="preview-tax-form",
            ),
            path(
                "update-tax-settings",
                payroll_report.update_tax_settings,
                name="update-tax-settings",
            ),
            path(
                "download-w2-w3-forms",
                payroll_report.download_w2_w3_forms,
                name="download-w2-w3-forms",
            ),
            path(
                "download-w2-w3-csv",
                payroll_report.download_w2_w3_csv,
                name="download-w2-w3-csv",
            ),
        ]
    )

if apps.is_installed("asset"):
    urlpatterns.extend(
        [
            path("asset-report", asset_report.asset_report, name="asset-report"),
            path("asset-pivot", asset_report.asset_pivot, name="asset-pivot"),
        ]
    )

if apps.is_installed("pms"):
    urlpatterns.extend(
        [
            path("pms-report", pms_report.pms_report, name="pms-report"),
            path("pms-pivot", pms_report.pms_pivot, name="pms-pivot"),
        ]
    )
