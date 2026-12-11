from django.apps import apps
from django.core.exceptions import PermissionDenied
from django.http import JsonResponse
from django.shortcuts import render
from django.utils.dateparse import parse_date
from django.views.decorators.cache import never_cache

if apps.is_installed("payroll"):
    import base64

    from base.models import Company
    from horilla.decorators import login_required, permission_required
    from payroll.filters import PayslipFilter
    from payroll.methods.tax_reporting import taxable_gross_from_pay_head
    from payroll.models.models import Payslip
    from payroll.models.tax_models import PayrollSettings

    TAX_FORM_TYPES = ("941", "940", "DE9", "DE9C")

    def split_dollars_cents(amount):
        """Splits a float amount into (dollars, cents) strings."""
        if amount is None:
            return "", ""
        try:
            val = float(amount)
            dollars = int(val)
            cents = int(round((val - dollars) * 100))
            return str(dollars), f"{cents:02d}"
        except (ValueError, TypeError):
            return "", ""

    def _get_selected_company(request):
        selected_company = request.session.get("selected_company")
        if not selected_company or selected_company == "all":
            return None
        return Company.objects.filter(id=selected_company).first()

    def _get_payroll_settings(request, create=False):
        company = _get_selected_company(request)
        if company:
            if create:
                settings, _ = PayrollSettings.objects.get_or_create(company_id=company)
                return settings
            return PayrollSettings.objects.filter(company_id=company).first()
        if create:
            settings, _ = PayrollSettings.objects.get_or_create(company_id=None)
            return settings
        return PayrollSettings.objects.filter(company_id=None).first() or PayrollSettings.objects.first()

    @login_required
    @permission_required(perm="payroll.view_payslip")
    def payroll_report(request):
        company = "all"
        selected_company = request.session.get("selected_company")
        if selected_company != "all":
            company = Company.objects.filter(id=selected_company).first()

        if request.user.has_perm("payroll.view_payslip"):
            payslips = Payslip.objects.all()
        else:
            payslips = Payslip.objects.filter(
                employee_id__employee_user_id=request.user
            )

        filter_form = PayslipFilter(request.GET, payslips)
        tax_settings = _get_payroll_settings(request, create=False)

        return render(
            request,
            "report/payroll_report.html",
            {"company": company, "f": filter_form, "tax_settings": tax_settings},
        )

    @login_required
    @permission_required(perm="payroll.view_payslip")
    def update_tax_settings(request):
        if request.method != "POST":
            return JsonResponse(
                {"success": False, "message": "Only POST method is allowed."}, status=405
            )

        settings = _get_payroll_settings(request, create=True)

        settings.tax_designee_name = request.POST.get("third_party_designee_name", "").strip()
        settings.tax_designee_phone = request.POST.get("third_party_designee_phone", "").strip()
        settings.tax_designee_pin = request.POST.get("third_party_designee_pin", "").strip()
        settings.tax_signer_name = request.POST.get("signer_name", "").strip()
        settings.tax_signer_title = request.POST.get("signer_title", "").strip()
        settings.tax_signer_phone = request.POST.get("signer_daytime_phone", "").strip()
        settings.tax_seasonal_employer = str(
            request.POST.get("seasonal_employer", "")
        ).strip().lower() in {"1", "true", "yes", "on", "y"}

        settings.save(
            update_fields=[
                "tax_designee_name",
                "tax_designee_phone",
                "tax_designee_pin",
                "tax_signer_name",
                "tax_signer_title",
                "tax_signer_phone",
                "tax_seasonal_employer",
            ]
        )

        return JsonResponse(
            {"success": True, "message": "Tax settings saved successfully."}
        )

    @login_required
    @permission_required(perm="payroll.view_payslip")
    def payroll_pivot(request):
        model_type = request.GET.get("model", "payslip")

        if model_type == "payslip":
            qs = Payslip.objects.all()

            if employee_id := request.GET.getlist("employee_id"):
                qs = qs.filter(employee_id__id__in=employee_id)
            if status := request.GET.get("status"):
                qs = qs.filter(status=status)
            if group_name := request.GET.get("group_name"):
                qs = qs.filter(group_name=group_name)

            start_date_from = parse_date(request.GET.get("start_date_from", ""))
            start_date_to = parse_date(request.GET.get("start_date_till", ""))
            if start_date_from:
                qs = qs.filter(start_date__gte=start_date_from)
            if start_date_to:
                qs = qs.filter(start_date__lte=start_date_to)

            end_date_from = parse_date(request.GET.get("end_date_from", ""))
            end_date_to = parse_date(request.GET.get("end_date_till", ""))
            if end_date_from:
                qs = qs.filter(end_date__gte=end_date_from)
            if end_date_to:
                qs = qs.filter(end_date__lte=end_date_to)

            # Gross Pay Range
            gross_pay_gte = request.GET.get("gross_pay__gte")
            gross_pay_lte = request.GET.get("gross_pay__lte")
            if gross_pay_gte:
                qs = qs.filter(gross_pay__gte=gross_pay_gte)
            if gross_pay_lte:
                qs = qs.filter(gross_pay__lte=gross_pay_lte)

            # Deduction Range
            deduction_gte = request.GET.get("deduction__gte")
            deduction_lte = request.GET.get("deduction__lte")
            if deduction_gte:
                qs = qs.filter(deduction__gte=deduction_gte)
            if deduction_lte:
                qs = qs.filter(deduction__lte=deduction_lte)

            # Net Pay Range
            net_pay_gte = request.GET.get("net_pay__gte")
            net_pay_lte = request.GET.get("net_pay__lte")
            if net_pay_gte:
                qs = qs.filter(net_pay__gte=net_pay_gte)
            if net_pay_lte:
                qs = qs.filter(net_pay__lte=net_pay_lte)

            data = list(
                qs.values(
                    "id",  # Include payslip ID to fetch pay_head_data later
                    "employee_id__employee_first_name",
                    "employee_id__employee_last_name",
                    "employee_id__gender",
                    "employee_id__email",
                    "employee_id__phone",
                    "start_date",
                    "end_date",
                    "contract_wage",
                    "basic_pay",
                    "gross_pay",
                    "deduction",
                    "net_pay",
                    "group_name",
                    "status",
                    "employee_id__employee_work_info__department_id__department",
                    "employee_id__employee_work_info__job_role_id__job_role",
                    "employee_id__employee_work_info__job_position_id__job_position",
                    "employee_id__employee_work_info__work_type_id__work_type",
                    "employee_id__employee_work_info__shift_id__employee_shift",
                    "employee_id__employee_work_info__employee_type_id__employee_type",
                    "employee_id__employee_work_info__experience",
                )
            )

            choice_gender = {
                "male": "Male",
                "female": "Female",
                "other": "Other",
            }

            STATUS = {
                "draft": "Draft",
                "review_ongoing": "Review Ongoing",
                "confirmed": "Confirmed",
                "paid": "Paid",
            }

            # Fetch pay_head_data separately and map by payslip ID
            payslip_ids = [item["id"] for item in data]
            pay_head_data_dict = dict(
                Payslip.objects.filter(id__in=payslip_ids).values_list(
                    "id", "pay_head_data"
                )
            )

            data_list = []
            for item in data:
                # Load pay_head_data for current payslip
                pay_head_data = pay_head_data_dict.get(item["id"], {})

                # Extract allowances and deductions
                allowances = pay_head_data.get("allowances", [])
                deductions = pay_head_data.get(
                    "pretax_deductions", []
                ) + pay_head_data.get("post_tax_deductions", []) + pay_head_data.get("tax_deductions", [])

                # Prepare allowance and deduction lists with properly rounded amounts
                # Format: "Title (Amount)" for better readability
                allowance_titles = (
                    ", ".join([f"{allowance['title']} ({round(float(allowance['amount'] or 0), 2)})" for allowance in allowances]) or "-"
                )
                
                # We keep the raw amount lists for the separate columns if needed, 
                # but valid CSV export often benefits from the paired string.
                allowance_amounts = (
                    ", ".join(
                        [
                            str(round(float(allowance["amount"] or 0), 2))
                            for allowance in allowances
                        ]
                    )
                    or "-"
                )

                deduction_titles = (
                    ", ".join([f"{deduction['title']} ({round(float(deduction['amount'] or 0), 2)})" for deduction in deductions]) or "-"
                )
                
                deduction_amounts = (
                    ", ".join(
                        [
                            str(round(float(deduction["amount"] or 0), 2))
                            for deduction in deductions
                        ]
                    )
                    or "-"
                )

                # Calculate total allowance amount
                total_allowance_amount = sum(
                    [
                        round(float(allowance["amount"] or 0), 2)
                        for allowance in allowances
                    ]
                )

                # Calculate total deduction amount
                total_deduction_amount = sum(
                    [
                        round(float(deduction["amount"] or 0), 2)
                        for deduction in deductions
                    ]
                )
                
                # Add Federal Tax to Total Deductions
                # It is stored as a direct key in pay_head_data
                federal_tax_amount = round(float(pay_head_data.get("federal_tax", 0) or 0), 2)
                total_deduction_amount += federal_tax_amount

                # Main data structure
                row_data = {
                        "Employee": f"{item['employee_id__employee_first_name']} {item['employee_id__employee_last_name']}",
                        "Gender": choice_gender.get(item["employee_id__gender"]),
                        "Email": item["employee_id__email"],
                        "Phone": item["employee_id__phone"],
                        "Department": (
                            item[
                                "employee_id__employee_work_info__department_id__department"
                            ]
                            if item[
                                "employee_id__employee_work_info__department_id__department"
                            ]
                            else "-"
                        ),
                        "Job Position": (
                            item[
                                "employee_id__employee_work_info__job_position_id__job_position"
                            ]
                            if item[
                                "employee_id__employee_work_info__job_position_id__job_position"
                            ]
                            else "-"
                        ),
                        "Job Role": (
                            item[
                                "employee_id__employee_work_info__job_role_id__job_role"
                            ]
                            if item[
                                "employee_id__employee_work_info__job_role_id__job_role"
                            ]
                            else "-"
                        ),
                        "Work Type": (
                            item[
                                "employee_id__employee_work_info__work_type_id__work_type"
                            ]
                            if item[
                                "employee_id__employee_work_info__work_type_id__work_type"
                            ]
                            else "-"
                        ),
                        "Shift": (
                            item[
                                "employee_id__employee_work_info__shift_id__employee_shift"
                            ]
                            if item[
                                "employee_id__employee_work_info__shift_id__employee_shift"
                            ]
                            else "-"
                        ),
                        "Employee Type": (
                            item[
                                "employee_id__employee_work_info__employee_type_id__employee_type"
                            ]
                            if item[
                                "employee_id__employee_work_info__employee_type_id__employee_type"
                            ]
                            else "-"
                        ),
                        "Payslip Start Date": item["start_date"],
                        "Payslip End Date": item["end_date"],
                        "Batch Name": item["group_name"] if item["group_name"] else "-",
                        "Contract Wage": round(float(item["contract_wage"] or 0), 2),
                        "Basic Salary": round(float(item["basic_pay"] or 0), 2),
                        
                        # Consolidated columns (Optional, kept for backward compat or summary)
                        "Allowance Title": allowance_titles,
                        "Allowance Amount": allowance_amounts, 
                        "Total Allowance Amount": round(total_allowance_amount, 2),
                        
                        "Gross Pay": round(float(item["gross_pay"] or 0), 2),
                        
                        "Deduction Title": deduction_titles,
                        "Deduction Amount": deduction_amounts,
                        "Total Deductions": round(total_deduction_amount, 2),
                        
                        # Net Pay should be Gross - Total Deductions
                        # We use the calculated totals to ensure math adds up visually
                        "Net Pay": round(float(item["gross_pay"] or 0) - total_deduction_amount, 2),
                        "Status": STATUS.get(item["status"]),
                        "Experience": round(
                            float(
                                item["employee_id__employee_work_info__experience"] or 0
                            ),
                            2,
                        ),
                }

                # --- FLATTEN DYNAMIC COLUMNS ---
                # Add each Allowance as a separate column
                for allowance in allowances:
                    col_name = f"Allowance - {allowance['title']}"
                    row_data[col_name] = round(float(allowance["amount"] or 0), 2)

                # Add each Deduction as a separate column
                for deduction in deductions:
                    col_name = f"Deduction - {deduction['title']}"
                    row_data[col_name] = round(float(deduction["amount"] or 0), 2)

                # Add Federal Tax as a specific Deduction column
                # It is stored as a direct key in pay_head_data, not in the deductions list
                federal_tax_amount = round(float(pay_head_data.get("federal_tax", 0) or 0), 2)
                if federal_tax_amount > 0:
                    row_data["Deduction - Federal Withholding"] = federal_tax_amount

                data_list.append(row_data)

        elif model_type == "allowance":

            payslips = Payslip.objects.all()

            payslip_filter = PayslipFilter(request.GET, queryset=payslips)
            filtered_qs = payslip_filter.qs  # This uses all custom filters you defined

            data = list(
                filtered_qs.values(
                    "id",  # Include payslip ID to fetch pay_head_data later
                    "employee_id__employee_first_name",
                    "employee_id__employee_last_name",
                    "employee_id__gender",
                    "employee_id__email",
                    "employee_id__phone",
                    "start_date",
                    "end_date",
                    "status",
                    "employee_id__employee_work_info__department_id__department",
                    "employee_id__employee_work_info__job_role_id__job_role",
                    "employee_id__employee_work_info__job_position_id__job_position",
                    "employee_id__employee_work_info__work_type_id__work_type",
                    "employee_id__employee_work_info__shift_id__employee_shift",
                )
            )

            choice_gender = {
                "male": "Male",
                "female": "Female",
                "other": "Other",
            }

            STATUS = {
                "draft": "Draft",
                "review_ongoing": "Review Ongoing",
                "confirmed": "Confirmed",
                "paid": "Paid",
            }

            # Fetch pay_head_data separately and map by payslip ID
            payslip_ids = [item["id"] for item in data]
            pay_head_data_dict = dict(
                Payslip.objects.filter(id__in=payslip_ids).values_list(
                    "id", "pay_head_data"
                )
            )

            data_list = []
            for item in data:
                # Load pay_head_data for current payslip
                pay_head_data = pay_head_data_dict.get(item["id"], {})

                # Combine Allowances and Deductions in a single section
                all_pay_data = []

                # Add Allowances to combined data
                for allowance in pay_head_data.get("allowances", []):
                    all_pay_data.append(
                        {
                            "Pay Type": "Allowance",
                            "Title": allowance["title"],
                            "Amount": round(float(allowance["amount"] or 0), 2),
                        }
                    )

                # Add Deductions to combined data
                for deduction in pay_head_data.get(
                    "pretax_deductions", []
                ) + pay_head_data.get("post_tax_deductions", []) + pay_head_data.get("tax_deductions", []):
                    all_pay_data.append(
                        {
                            "Pay Type": "Deduction",
                            "Title": deduction["title"],
                            "Amount": round(float(deduction["amount"] or 0), 2),
                        }
                    )

                # Add Federal Tax as a specific Deduction
                federal_tax_amount = round(float(pay_head_data.get("federal_tax", 0) or 0), 2)
                if federal_tax_amount > 0:
                    all_pay_data.append(
                        {
                            "Pay Type": "Deduction",
                            "Title": "Federal Withholding",
                            "Amount": federal_tax_amount,
                        }
                    )

                # Add combined data to main data list
                for pay_item in all_pay_data:
                    data_list.append(
                        {
                            "Employee": f"{item['employee_id__employee_first_name']} {item['employee_id__employee_last_name']}",
                            "Gender": choice_gender.get(item["employee_id__gender"]),
                            "Email": item["employee_id__email"],
                            "Phone": item["employee_id__phone"],
                            "Department": (
                                item[
                                    "employee_id__employee_work_info__department_id__department"
                                ]
                                if item[
                                    "employee_id__employee_work_info__department_id__department"
                                ]
                                else "-"
                            ),
                            "Job Position": (
                                item[
                                    "employee_id__employee_work_info__job_position_id__job_position"
                                ]
                                if item[
                                    "employee_id__employee_work_info__job_position_id__job_position"
                                ]
                                else "-"
                            ),
                            "Job Role": (
                                item[
                                    "employee_id__employee_work_info__job_role_id__job_role"
                                ]
                                if item[
                                    "employee_id__employee_work_info__job_role_id__job_role"
                                ]
                                else "-"
                            ),
                            "Work Type": (
                                item[
                                    "employee_id__employee_work_info__work_type_id__work_type"
                                ]
                                if item[
                                    "employee_id__employee_work_info__work_type_id__work_type"
                                ]
                                else "-"
                            ),
                            "Shift": (
                                item[
                                    "employee_id__employee_work_info__shift_id__employee_shift"
                                ]
                                if item[
                                    "employee_id__employee_work_info__shift_id__employee_shift"
                                ]
                                else "-"
                            ),
                            "Payslip Start Date": item["start_date"],
                            "Payslip End Date": item["end_date"],
                            "Allowance & Deduction": pay_item["Pay Type"],
                            "Allowance & Deduction Title": pay_item["Title"],
                            "Allowance & Deduction Amount": pay_item["Amount"],
                            "Status": STATUS.get(item["status"]),
                        }
                    )

        elif model_type == "employer_liability":
            from payroll.methods.tax_reporting import calculate_tax_liability
            
            payslips = Payslip.objects.all()
            payslip_filter = PayslipFilter(request.GET, queryset=payslips)
            filtered_qs = payslip_filter.qs

            # Use Unified Tax Logic
            result = calculate_tax_liability(filtered_qs)
            data_list = result["detailed_liability"]

        elif model_type == "cash_requirement":
            from django.db.models import Sum
            
            payslips = Payslip.objects.all()
            payslip_filter = PayslipFilter(request.GET, queryset=payslips)
            filtered_qs = payslip_filter.qs
            
            # 1. Net Pay (Transfer to Employees)
            total_net_pay = filtered_qs.aggregate(Sum("net_pay"))["net_pay__sum"] or 0.0
            
            # 2. Taxes (Transfer to IRS/State)
            # We need to sum (Employer Liability + Employee Withheld)
            # Iterate to calculate exact tax liability
            total_tax_liability = 0.0
            total_benefit_liability = 0.0

            # Using a simplified iteration similar to employer_liability reporting
            # but aggregating totals instead of per-employee list
            
            # We need to inspect deductions to separate Taxes vs Benefits if possible.
            # Currently 'tax_deductions' are usually separated in pay_head_data structure.
            # Or we look at DeductionConfig.title / type if available.
            
            # Let's fetch all relevant data
            data = list(filtered_qs.values("id", "gross_pay", "basic_pay"))
            payslip_ids = [item["id"] for item in data]
            pay_head_data_dict = dict(
                Payslip.objects.filter(id__in=payslip_ids).values_list("id", "pay_head_data")
            )
            
            from payroll.models.models import Deduction
            all_deduction_ids = set()
            for ph_data in pay_head_data_dict.values():
                 # Look at all deduction types
                 deductions = ph_data.get("pretax_deductions", []) + ph_data.get("post_tax_deductions", []) + ph_data.get("tax_deductions", [])
                 for d in deductions:
                     all_deduction_ids.add(d["deduction_id"])
            
            deduction_map = {
                d["id"]: d for d in Deduction.objects.filter(id__in=all_deduction_ids).values("id", "title", "employer_rate", "based_on")
            }
            
            for item in data:
                ph_data = pay_head_data_dict.get(item["id"], {})
                # Aggregate Taxes
                for d in ph_data.get("tax_deductions", []):
                    # For tax_deductions list, it's usually statutory taxes
                    amount = float(d.get("amount", 0)) # Employee share
                    
                    # Calculate Employer share
                    ded_config = deduction_map.get(d["deduction_id"])
                    employer_share = 0.0
                    if ded_config:
                        rate = float(ded_config["employer_rate"]) if ded_config["employer_rate"] else 0.0
                        if "employer_contribution_rate" in d:
                             rate = float(d["employer_contribution_rate"])
                        
                        if rate > 0:
                            base = 0.0
                            if ded_config["based_on"] == "gross_pay": base = float(item["gross_pay"] or 0)
                            elif ded_config["based_on"] == "basic_pay": base = float(item["basic_pay"] or 0)
                            elif ded_config["based_on"] == "taxable_gross_pay":
                                base = float(taxable_gross_from_pay_head(ph_data, item["gross_pay"] or 0))
                            
                            employer_share = (base * rate) / 100.0
                    
                    total_tax_liability += (amount + employer_share)

                # Aggregate Other Deductions (Benefits)
                # Assuming pretax/posttax are non-statutory benefits/insurance
                for d in ph_data.get("pretax_deductions", []) + ph_data.get("post_tax_deductions", []):
                     amount = float(d.get("amount", 0))
                     # Add employer share if any? (Complex benefit logic might be here, ignoring for basic cash req)
                     total_benefit_liability += amount

            data_list = [
                {
                    "Category": "Net Pay",
                    "Payee": "Employees",
                    "Amount": round(total_net_pay, 2)
                },
                {
                    "Category": "Taxes",
                    "Payee": "Federal/State Agencies",
                    "Amount": round(total_tax_liability, 2)
                },
                {
                    "Category": "Deductions/Benefits",
                    "Payee": "Benefit Vendors",
                    "Amount": round(total_benefit_liability, 2)
                },
                {
                    "Category": "TOTAL CASH REQUIRED",
                    "Payee": "-",
                    "Amount": round(total_net_pay + total_tax_liability + total_benefit_liability, 2)
                }
            ]

        else:
            data_list = []

        return JsonResponse(data_list, safe=False)


    @login_required
    @permission_required(perm="payroll.view_payslip")
    def _build_tax_form_data(request):
        from django.db.models import Sum
        from payroll.methods.tax_reporting import calculate_tax_liability

        payslips = Payslip.objects.all()
        selected_company = request.session.get("selected_company")
        if selected_company and selected_company != "all":
            payslips = payslips.filter(
                employee_id__employee_work_info__company_id=selected_company
            )

        start_date_from = parse_date(request.GET.get("start_date_from", ""))
        start_date_to = parse_date(request.GET.get("start_date_till", ""))
        if start_date_from:
            payslips = payslips.filter(start_date__gte=start_date_from)
        if start_date_to:
            payslips = payslips.filter(start_date__lte=start_date_to)

        end_date_from = parse_date(request.GET.get("end_date_from", ""))
        end_date_to = parse_date(request.GET.get("end_date_till", ""))
        if end_date_from:
            payslips = payslips.filter(end_date__gte=end_date_from)
        if end_date_to:
            payslips = payslips.filter(end_date__lte=end_date_to)

        comp = None
        company_name = "Horilla HR"
        company_address = "123 Business Rd"
        employer_ein = "00-0000000"

        if selected_company and selected_company != "all":
            comp = Company.objects.filter(id=selected_company).first()
        if not comp:
            comp = Company.objects.first()

        if comp:
            company_name = comp.company
            addr_parts = [comp.address, comp.city, comp.state, comp.zip, comp.country]
            company_address = ", ".join([p for p in addr_parts if p])
            employer_ein = getattr(comp, "company_registration_number", "00-0000000")
        
        state_employer_id = request.GET.get("state_employer_id", employer_ein)
        tax_settings = _get_payroll_settings(request, create=False)

        result = calculate_tax_liability(
            payslips, company=comp if selected_company and selected_company != "all" else None
        )
        aggregates = result["form_aggregates"]
        total_gross = payslips.aggregate(Sum("gross_pay"))["gross_pay__sum"] or 0.0
        employee_count = payslips.values("employee_id").distinct().count()

        emp_addr = getattr(comp, "address", "")
        emp_city = getattr(comp, "city", "") if comp else ""
        emp_state = getattr(comp, "state", "") if comp else ""
        emp_zip = getattr(comp, "zip", "") if comp else ""

        addr_parts = emp_addr.split(" ", 1)
        addr_number = addr_parts[0] if len(addr_parts) > 0 else ""
        addr_street = addr_parts[1] if len(addr_parts) > 1 else ""
        addr_suite = ""

        def split_amt(val):
            v = round(float(val or 0), 2)
            sign = ""
            if v < 0:
                sign = "-"
            dollars = int(abs(v))
            cents = int(round((abs(v) - dollars) * 100))
            return f"{sign}{dollars}", f"{cents:02d}"

        def parse_bool_param(name, default=False):
            raw = request.GET.get(name, "")
            if raw == "":
                return default
            return str(raw).strip().lower() in {"1", "true", "yes", "on", "y"}

        def parse_text_param(name, default=""):
            raw = str(request.GET.get(name, "")).strip()
            return raw if raw else default

        def parse_amount_param(name):
            raw = str(request.GET.get(name, "")).strip()
            if not raw:
                return None
            try:
                return round(float(raw), 2)
            except (TypeError, ValueError):
                return None

        import datetime

        today = datetime.date.today()
        reference_date = start_date_from or end_date_from or start_date_to or end_date_to or today
        quarter_idx = (reference_date.month - 1) // 3

        q_val = "Yes"
        q_map = {"quarter_1": "", "quarter_2": "", "quarter_3": "", "quarter_4": ""}
        if quarter_idx == 0:
            q_map["quarter_1"] = q_val
        elif quarter_idx == 1:
            q_map["quarter_2"] = q_val
        elif quarter_idx == 2:
            q_map["quarter_3"] = q_val
        else:
            q_map["quarter_4"] = q_val

        # Item C (Total Subject Wages): Format with decimal for single box Item C (DE9)
        total_w_d, total_w_c = split_amt(total_gross)
        total_wages_str = f"{total_w_d}.{total_w_c}"
        
        ui_w_val = float(aggregates["DE9"]["unemployment_insurance_wages"] or 0)
        # Item D2 (UI Taxable Wages) expects whole dollars only
        ui_w_d = str(int(round(ui_w_val)))
        ui_w_c = ""

        sdi_w_val = float(aggregates["DE9"]["sdi_wages"] or 0)
        # Item F2 also expects whole dollars only
        sdi_w_d = str(int(round(sdi_w_val)))
        sdi_w_c = ""
        
        fit_val = float(aggregates["941"]["federal_income_tax"] or 0)
        ssw_val = float(aggregates["941"]["social_security_wages"] or 0)
        sst_val = float(aggregates["941"]["social_security_tax"] or 0)
        medw_val = float(aggregates["941"]["medicare_wages"] or 0)
        medt_val = float(aggregates["941"]["medicare_tax"] or 0)
        total_ssmed_val = sst_val + medt_val
        total_tax_val = fit_val + sst_val + medt_val

        fit_d, fit_c = split_amt(fit_val)
        ssw_d, ssw_c = split_amt(ssw_val)
        sst_d, sst_c = split_amt(sst_val)
        medw_d, medw_c = split_amt(medw_val)
        medt_d, medt_c = split_amt(medt_val)
        total_ssmed_d, total_ssmed_c = split_amt(total_ssmed_val)
        total_tax_d, total_tax_c = split_amt(total_tax_val)
        futa_w_d, futa_w_c = split_amt(aggregates["940"]["total_futa_wages"])
        futa_l_d, futa_l_c = split_amt(aggregates["940"]["futa_liability"])

        # Part 2 (Deposit Schedule) automation
        deposit_schedule = str(request.GET.get("deposit_schedule", "")).strip().lower()
        if deposit_schedule not in {"line12_less_2500", "monthly", "semiweekly"}:
            deposit_schedule = "line12_less_2500" if total_tax_val < 2500 else "monthly"

        month1_manual = parse_amount_param("monthly_tax_liability_month1")
        month2_manual = parse_amount_param("monthly_tax_liability_month2")
        month3_manual = parse_amount_param("monthly_tax_liability_month3")
        quarter_total_manual = parse_amount_param("quarter_total_tax_liability")

        quarter_months = [quarter_idx * 3 + 1, quarter_idx * 3 + 2, quarter_idx * 3 + 3]
        month_liabilities = [0.0, 0.0, 0.0]
        if any(v is not None for v in [month1_manual, month2_manual, month3_manual]):
            month_liabilities = [month1_manual or 0.0, month2_manual or 0.0, month3_manual or 0.0]
        else:
            month_gross = {quarter_months[0]: 0.0, quarter_months[1]: 0.0, quarter_months[2]: 0.0}
            for payslip in payslips:
                pay_date = getattr(payslip, "start_date", None) or getattr(payslip, "end_date", None)
                if not pay_date or pay_date.month not in month_gross:
                    continue
                month_gross[pay_date.month] += float(getattr(payslip, "gross_pay", 0) or 0)

            gross_total = sum(month_gross.values())
            if gross_total > 0:
                raw_m1 = round(total_tax_val * (month_gross[quarter_months[0]] / gross_total), 2)
                raw_m2 = round(total_tax_val * (month_gross[quarter_months[1]] / gross_total), 2)
                raw_m3 = round(total_tax_val - raw_m1 - raw_m2, 2)
                month_liabilities = [raw_m1, raw_m2, raw_m3]

        quarter_total_liability = round(
            quarter_total_manual if quarter_total_manual is not None else sum(month_liabilities), 2
        )

        month1_d, month1_c = split_amt(month_liabilities[0])
        month2_d, month2_c = split_amt(month_liabilities[1])
        month3_d, month3_c = split_amt(month_liabilities[2])
        qtotal_d, qtotal_c = split_amt(quarter_total_liability)

        business_closed = parse_bool_param("business_closed", default=False)
        seasonal_employer = parse_bool_param(
            "seasonal_employer",
            default=bool(
                getattr(tax_settings, "tax_seasonal_employer", False) if tax_settings else False
            ),
        )
        final_wage_date = parse_date(request.GET.get("final_wage_date", ""))
        final_wage_date_str = final_wage_date.strftime("%m/%d/%Y") if final_wage_date else ""

        third_party_choice = str(request.GET.get("third_party_designee", "")).strip().lower()
        if third_party_choice == "yes":
            third_party_yes = "Yes"
            third_party_no = ""
        elif third_party_choice == "no":
            third_party_yes = ""
            third_party_no = "Yes"
        else:
            third_party_yes = ""
            third_party_no = "Yes"

        designee_name = parse_text_param(
            "third_party_designee_name",
            default=getattr(tax_settings, "tax_designee_name", "") if tax_settings else "",
        )
        designee_phone = parse_text_param(
            "third_party_designee_phone",
            default=getattr(tax_settings, "tax_designee_phone", "") if tax_settings else "",
        )
        designee_pin = parse_text_param(
            "third_party_designee_pin",
            default=getattr(tax_settings, "tax_designee_pin", "") if tax_settings else "",
        )
        signer_name = parse_text_param(
            "signer_name",
            default=(
                getattr(tax_settings, "tax_signer_name", "") if tax_settings else ""
            ) or company_name,
        )
        signer_title = parse_text_param(
            "signer_title",
            default=getattr(tax_settings, "tax_signer_title", "") if tax_settings else "",
        )
        signer_daytime_phone = parse_text_param(
            "signer_daytime_phone",
            default=getattr(tax_settings, "tax_signer_phone", "") if tax_settings else "",
        )

        ein_digits = "".join(ch for ch in str(employer_ein or "") if ch.isdigit())
        ein_part1 = ein_digits[:2]
        ein_part2 = ein_digits[2:]

        data = {
            "employer_name": company_name,
            "employer_trade_name": getattr(comp, "company_trade_name", ""),
            "employer_address": company_address, # Combined address for DE9 Text3 mapping
            "employer_address_number": addr_number,
            "employer_address_street": addr_street,
            "employer_address_suite": addr_suite,
            "employer_city": emp_city,
            "employer_state": emp_state,
            "employer_zip": emp_zip,
            "employer_ein_part1": ein_part1,
            "employer_ein_part2": ein_part2,
            "employer_ein": employer_ein,
            "employer_name_page2": company_name,
            "employer_ein_page2_part1": ein_part1,
            "employer_ein_page2_part2": ein_part2,
            "employer_account_number": state_employer_id, 
            "employee_count": employee_count,

            **q_map,

            "total_wages_dollars": total_w_d,
            "total_wages_cents": total_w_c,
            "total_wages": total_wages_str,

            "federal_income_tax_dollars": fit_d,
            "federal_income_tax_cents": fit_c,

            "taxable_social_security_wages_dollars": ssw_d,
            "taxable_social_security_wages_cents": ssw_c,
            "taxable_social_security_tax_dollars": sst_d,
            "taxable_social_security_tax_cents": sst_c,

            "taxable_medicare_wages_dollars": medw_d,
            "taxable_medicare_wages_cents": medw_c,
            "taxable_medicare_tax_dollars": medt_d,
            "taxable_medicare_tax_cents": medt_c,

            "total_social_security_and_medicare_tax_dollars": total_ssmed_d,
            "total_social_security_and_medicare_tax_cents": total_ssmed_c,

            "total_taxes_before_adjustments_dollars": total_tax_d,
            "total_taxes_before_adjustments_cents": total_tax_c,
            "total_taxes_after_adjustments_dollars": total_tax_d,
            "total_taxes_after_adjustments_cents": total_tax_c,
            "total_taxes_after_credits_dollars": total_tax_d,
            "total_taxes_after_credits_cents": total_tax_c,
            "balance_due_dollars": total_tax_d,
            "balance_due_cents": total_tax_c,

            "deposit_schedule_line12_less_2500": "Yes" if deposit_schedule == "line12_less_2500" else "",
            "deposit_schedule_monthly": "Yes" if deposit_schedule == "monthly" else "",
            "deposit_schedule_semiweekly": "Yes" if deposit_schedule == "semiweekly" else "",
            "month_1_tax_liability_dollars": month1_d if deposit_schedule == "monthly" else "",
            "month_1_tax_liability_cents": month1_c if deposit_schedule == "monthly" else "",
            "month_2_tax_liability_dollars": month2_d if deposit_schedule == "monthly" else "",
            "month_2_tax_liability_cents": month2_c if deposit_schedule == "monthly" else "",
            "month_3_tax_liability_dollars": month3_d if deposit_schedule == "monthly" else "",
            "month_3_tax_liability_cents": month3_c if deposit_schedule == "monthly" else "",
            "quarter_total_tax_liability_dollars": qtotal_d if deposit_schedule == "monthly" else "",
            "quarter_total_tax_liability_cents": qtotal_c if deposit_schedule == "monthly" else "",

            "business_closed_or_stopped_paying_wages": "Yes" if business_closed else "",
            "final_date_wages_paid": final_wage_date_str,
            "seasonal_employer": "Yes" if seasonal_employer else "",

            "third_party_designee_yes": third_party_yes,
            "third_party_designee_name": designee_name,
            "third_party_designee_phone": designee_phone,
            "third_party_designee_pin": designee_pin,
            "third_party_designee_no": third_party_no,

            "signer_name": signer_name,
            "signer_title": signer_title,
            "signer_daytime_phone": signer_daytime_phone,
            "paid_preparer_self_employed": "Yes" if parse_bool_param("paid_preparer_self_employed", default=False) else "",
            "paid_preparer_name": request.GET.get("paid_preparer_name", ""),
            "paid_preparer_ptin": request.GET.get("paid_preparer_ptin", ""),
            "paid_preparer_firm_name": request.GET.get("paid_preparer_firm_name", ""),
            "paid_preparer_ein": request.GET.get("paid_preparer_ein", ""),
            "paid_preparer_address": request.GET.get("paid_preparer_address", ""),
            "paid_preparer_phone": request.GET.get("paid_preparer_phone", ""),
            "paid_preparer_city": request.GET.get("paid_preparer_city", ""),
            "paid_preparer_state": request.GET.get("paid_preparer_state", ""),
            "paid_preparer_zip": request.GET.get("paid_preparer_zip", ""),

            "voucher_ein_part1": ein_part1,
            "voucher_ein_part2": ein_part2,
            "voucher_amount_dollars": total_tax_d,
            "voucher_amount_cents": total_tax_c,
            "voucher_q1": q_map["quarter_1"],
            "voucher_q2": q_map["quarter_2"],
            "voucher_q3": q_map["quarter_3"],
            "voucher_q4": q_map["quarter_4"],
            "voucher_business_name": company_name,
            "voucher_address": getattr(comp, "address", ""),
            "voucher_city_state_zip": f"{emp_city}, {emp_state} {emp_zip}",

            "total_futa_wages_dollars": futa_w_d,
            "total_futa_wages_cents": futa_w_c,
            "futa_liability_dollars": futa_l_d,
            "futa_liability_cents": futa_l_c,
            "futa_liability_total_dollars": futa_l_d,
            "futa_liability_total_cents": futa_l_c,
            "futa_balance_due_dollars": futa_l_d,
            "futa_balance_due_cents": futa_l_c,

            "pit_wages": round(aggregates["DE9"]["pit_wages"], 2),
            "total_pit_wages": round(aggregates["DE9"]["pit_wages"], 2),
            "pit_withheld": round(aggregates["DE9"]["pit_withheld"], 2),
            "ui_wages": round(aggregates["DE9"]["unemployment_insurance_wages"], 2),
            "ui_tax": round(aggregates["DE9"]["unemployment_insurance_tax"], 2),
            "ett_wages": round(aggregates["DE9"]["ett_wages"], 2),
            "ett_tax": round(aggregates["DE9"]["ett_tax"], 2),
            "sdi_wages": round(aggregates["DE9"]["sdi_wages"], 2),
            "sdi_tax": round(aggregates["DE9"]["sdi_tax"], 2),
            "subtotal": round(
                (aggregates["DE9"]["unemployment_insurance_tax"] or 0) + 
                (aggregates["DE9"]["ett_tax"] or 0) + 
                (aggregates["DE9"]["sdi_tax"] or 0) + 
                (aggregates["DE9"]["pit_withheld"] or 0), 2
            ),
            "less": 0.0,
            "total_taxes_due": round(
                (aggregates["DE9"]["unemployment_insurance_tax"] or 0) + 
                (aggregates["DE9"]["ett_tax"] or 0) + 
                (aggregates["DE9"]["sdi_tax"] or 0) + 
                (aggregates["DE9"]["pit_withheld"] or 0), 2
            ),
        }

        # Handle split dollars/cents for DE9
        for key in ["pit_wages", "pit_withheld", "ui_wages", "ui_tax", "ett_wages", "ett_tax", "sdi_wages", "sdi_tax", "subtotal", "less", "total_taxes_due"]:
            val = data.get(key, 0.0)
            d, c = split_dollars_cents(val)
            data[f"{key}_dollars"] = d
            data[f"{key}_cents"] = c

        data.update({
            "ui_rate": result.get("ui_rate", "3.4"), 
            "D1": result.get("ui_rate", "3.4"), 
            "ett_rate": result.get("ett_rate", "0.1"),
            "E1": result.get("ett_rate", "0.1"), 
            "sdi_rate": result.get("sdi_rate", "1.3"),
            "F1": result.get("sdi_rate", "1.3"), 
            "quarter": f"{quarter_idx + 1}",
            "Quarter": f"{quarter_idx + 1}", # Explicitly for DE9C mapping
            "year": f"{str(reference_date.year)[-2:]}",  # Last 2 digits for DE9C
            "Year": f"{str(reference_date.year)[-2:]}",  # Explicitly for DE9C Mapping
            "quarter_ended": f"{(quarter_idx + 1) * 3}/{31 if (quarter_idx + 1) in [1, 4] else 30}/{reference_date.year}",

            "employees": []
        })

        employee_aggregates = result.get("employee_aggregates", [])
        ssn_by_employee_id = {}
        for payslip in payslips.select_related("employee_id"):
            employee = payslip.employee_id
            if employee and employee.id not in ssn_by_employee_id:
                ssn_by_employee_id[employee.id] = getattr(employee, "ssn", "")

        data["employees"] = [
            {
                "first_name": row.get("first_name", ""),
                "last_name": row.get("last_name", ""),
                "ssn": ssn_by_employee_id.get(row.get("employee_id"), ""),
                "total_wages": round(float(row.get("total_wages", 0.0) or 0.0), 2),
                "pit_wages": round(float(row.get("pit_wages", 0.0) or 0.0), 2),
                "pit_withheld": round(float(row.get("pit_withheld", 0.0) or 0.0), 2),
            }
            for row in employee_aggregates
        ]

        # DE9C flattening: row 0 fields have no numeric suffix in PDF names,
        # while rows 1-6 are suffixed (e.g., SSN1..SSN6). We normalize by
        # always producing indexed internal keys (ssn_0..ssn_6) that mapping handles.
        de9c_rows = data["employees"][:7]

        for idx in range(7):
            row = de9c_rows[idx] if idx < len(de9c_rows) else {}
            first_name = str(row.get("first_name", "") or "").strip()
            middle_initial = (
                str(row.get("middle_initial", "") or "").strip()
                or str(row.get("mi", "") or "").strip()
                or str(row.get("middle_name", "") or "").strip()[:1]
            )
            data.update({
                f"ssn_{idx}": row.get("ssn", ""),
                f"first_name_{idx}": first_name,
                f"mi_{idx}": middle_initial[:1],
                f"last_name_{idx}": str(row.get("last_name", "") or "").strip(),
                f"total_subject_wages_{idx}": round(float(row.get("total_wages", 0.0) or 0.0), 2),
                f"pit_wages_{idx}": round(float(row.get("pit_wages", 0.0) or 0.0), 2),
                f"pit_withheld_{idx}": round(float(row.get("pit_withheld", 0.0) or 0.0), 2),
            })

        page_total_subject_wages = round(
            sum(float(row.get("total_wages", 0.0) or 0.0) for row in de9c_rows), 2
        )
        page_total_pit_wages = round(
            sum(float(row.get("pit_wages", 0.0) or 0.0) for row in de9c_rows), 2
        )
        page_total_pit_withheld = round(
            sum(float(row.get("pit_withheld", 0.0) or 0.0) for row in de9c_rows), 2
        )

        grand_total_subject_wages = round(
            sum(float(row.get("total_wages", 0.0) or 0.0) for row in data["employees"]), 2
        )
        grand_total_pit_wages = round(
            sum(float(row.get("pit_wages", 0.0) or 0.0) for row in data["employees"]), 2
        )
        grand_total_pit_withheld = round(
            sum(float(row.get("pit_withheld", 0.0) or 0.0) for row in data["employees"]), 2
        )

        data.update({
            "total_subject_wages_this_page": page_total_subject_wages,
            "total_pit_wages_this_page": page_total_pit_wages,
            "total_pit_withheld_this_page": page_total_pit_withheld,
            "grand_total_subject_wages": grand_total_subject_wages,
            "grand_total_pit_wages": grand_total_pit_wages,
            "grand_total_pit_withheld": grand_total_pit_withheld,
        })
        return data

    def _fill_tax_forms(form_data, form_types):
        from report.forms.tax_forms import TaxFormFiller

        filler = TaxFormFiller()
        filled_forms = {}
        for form_type in form_types:
            try:
                pdf_bytes = filler.fill_form(form_type, form_data)
            except Exception:
                continue
            if pdf_bytes:
                filled_forms[form_type] = pdf_bytes
        return filled_forms

    @login_required
    @permission_required(perm="payroll.view_payslip")
    @never_cache
    def download_tax_forms(request):
        if not request.user.is_active or not request.user.is_superuser:
            raise PermissionDenied
        import io
        import zipfile
        from django.http import HttpResponse

        form_data = _build_tax_form_data(request)
        filled_forms = _fill_tax_forms(form_data, TAX_FORM_TYPES)

        zip_buffer = io.BytesIO()
        has_files = bool(filled_forms)
        with zipfile.ZipFile(zip_buffer, "w") as zf:
            for form_type, pdf_bytes in filled_forms.items():
                zf.writestr(f"Form_{form_type}.pdf", pdf_bytes)

        if not has_files:
            with zipfile.ZipFile(zip_buffer, "w") as zf:
                zf.writestr("README.txt", "No PDF templates found in report/static/report/forms/. Please add f941.pdf, f940.pdf, etc.")

        response = HttpResponse(zip_buffer.getvalue(), content_type="application/zip")
        response['Content-Disposition'] = 'attachment; filename="tax_forms.zip"'
        return response

    @login_required
    @permission_required(perm="payroll.view_payslip")
    @never_cache
    def preview_tax_form(request):
        if not request.user.is_active or not request.user.is_superuser:
            raise PermissionDenied
        form_type = str(request.GET.get("form_type", "941")).strip().upper()
        if form_type not in TAX_FORM_TYPES:
            return JsonResponse(
                {"success": False, "message": f"Unsupported form_type: {form_type}"},
                status=400,
            )

        form_data = _build_tax_form_data(request)
        filled_forms = _fill_tax_forms(form_data, [form_type])
        pdf_bytes = filled_forms.get(form_type)
        if not pdf_bytes:
            return JsonResponse(
                {"success": False, "message": f"Unable to generate PDF for form {form_type}."},
                status=404,
            )

        return render(
            request,
            "report/pdf_editor.html",
            {"pdf_base64": base64.b64encode(pdf_bytes).decode("ascii")},
        )

    def _build_w2_w3_context_from_request(request):
        from report.forms.year_end_tax import build_w2_w3_context

        raw_year = str(request.GET.get("tax_year", "")).strip()
        try:
            tax_year = int(raw_year)
        except (TypeError, ValueError):
            tax_year = None

        reference_date = parse_date(request.GET.get("start_date_from", "")) or parse_date(
            request.GET.get("end_date_from", "")
        )
        if not tax_year and reference_date:
            tax_year = reference_date.year
        if not tax_year:
            import datetime
            tax_year = datetime.date.today().year

        payslips = Payslip.objects.filter(start_date__year=tax_year)
        selected_company = request.session.get("selected_company")
        if selected_company and selected_company != "all":
            payslips = payslips.filter(
                employee_id__employee_work_info__company_id=selected_company
            )

        status = request.GET.get("status")
        if status:
            payslips = payslips.filter(status=status)

        comp = None
        if selected_company and selected_company != "all":
            comp = Company.objects.filter(id=selected_company).first()
        if not comp:
            comp = Company.objects.first()

        ctx = build_w2_w3_context(payslips, company=comp, year=tax_year)
        tax_settings = _get_payroll_settings(request, create=False)
        if tax_settings and isinstance(ctx.get("w3_totals"), dict):
            ctx["w3_totals"].setdefault(
                "employer_contact_person", getattr(tax_settings, "tax_signer_name", "") or ""
            )
            ctx["w3_totals"].setdefault(
                "employer_phone", getattr(tax_settings, "tax_signer_phone", "") or ""
            )
        return ctx

    @login_required
    @permission_required(perm="payroll.view_payslip")
    @never_cache
    def download_w2_w3_csv(request):
        if not request.user.is_active or not request.user.is_superuser:
            raise PermissionDenied
        import io
        import zipfile
        from django.http import HttpResponse
        from report.forms.year_end_tax import generate_w2_csv, generate_w3_csv

        context = _build_w2_w3_context_from_request(request)
        zip_buffer = io.BytesIO()
        with zipfile.ZipFile(zip_buffer, "w") as zf:
            zf.writestr("W2.csv", generate_w2_csv(context))
            zf.writestr("W3.csv", generate_w3_csv(context))

        response = HttpResponse(zip_buffer.getvalue(), content_type="application/zip")
        response["Content-Disposition"] = 'attachment; filename="w2_w3_csv.zip"'
        return response

    @login_required
    @permission_required(perm="payroll.view_payslip")
    @never_cache
    def download_w2_w3_forms(request):
        if not request.user.is_active or not request.user.is_superuser:
            raise PermissionDenied
        import io
        import re
        import zipfile
        from django.http import HttpResponse
        from report.forms.tax_forms import TaxFormFiller

        def safe_name(value):
            cleaned = re.sub(r"[^A-Za-z0-9_-]+", "_", str(value or "").strip())
            return cleaned.strip("_") or "Employee"

        context = _build_w2_w3_context_from_request(request)
        filler = TaxFormFiller()

        zip_buffer = io.BytesIO()
        with zipfile.ZipFile(zip_buffer, "w") as zf:
            for index, row in enumerate(context.get("w2_rows", []), start=1):
                try:
                    pdf_bytes = filler.fill_form("W2", row)
                except Exception:
                    continue
                filename = "W2_{first}_{last}.pdf".format(
                    first=safe_name(row.get("employee_first_name")),
                    last=safe_name(row.get("employee_last_name")),
                )
                if filename == "W2_Employee_Employee.pdf":
                    filename = f"W2_Employee_{index}.pdf"
                zf.writestr(filename, pdf_bytes)

            try:
                w3_pdf = filler.fill_form("W3", context.get("w3_totals", {}))
            except Exception:
                w3_pdf = None
            if w3_pdf:
                zf.writestr("W3.pdf", w3_pdf)
            elif zf.namelist():
                from django.template.loader import render_to_string
                from xhtml2pdf import pisa

                w3_html = render_to_string(
                    "report/w3_summary_pdf.html",
                    {"w3": context.get("w3_totals", {})},
                )
                w3_buffer = io.BytesIO()
                w3_status = pisa.CreatePDF(w3_html, dest=w3_buffer)
                if not w3_status.err and w3_buffer.getvalue().startswith(b"%PDF-"):
                    zf.writestr("W3_Summary.pdf", w3_buffer.getvalue())

            if not zf.namelist():
                from report.forms.year_end_tax import generate_w2_csv, generate_w3_csv

                zf.writestr("W2.csv", generate_w2_csv(context))
                zf.writestr("W3.csv", generate_w3_csv(context))
                zf.writestr(
                    "README.txt",
                    "No W-2/W-3 PDF templates found. Included W2.csv and W3.csv instead. Add fw2.pdf and fw3.pdf to report/static/report/forms/ for PDF output.",
                )

        response = HttpResponse(zip_buffer.getvalue(), content_type="application/zip")
        response["Content-Disposition"] = 'attachment; filename="w2_w3_forms.zip"'
        return response

    def _filtered_payslips_from_request(request):
        if request.user.has_perm("payroll.view_payslip"):
            qs = Payslip.objects.all()
        else:
            qs = Payslip.objects.filter(employee_id__employee_user_id=request.user)

        selected_company = request.session.get("selected_company")
        if selected_company and selected_company != "all":
            qs = qs.filter(
                employee_id__employee_work_info__company_id=selected_company
            )

        if employee_id := [eid for eid in request.GET.getlist("employee_id") if eid]:
            qs = qs.filter(employee_id__id__in=employee_id)
        if status := request.GET.get("status"):
            qs = qs.filter(status=status)
        if group_name := request.GET.get("group_name"):
            qs = qs.filter(group_name=group_name)

        filter_bounds = (
            ("start_date_from", "start_date__gte", parse_date),
            ("start_date_till", "start_date__lte", parse_date),
            ("end_date_from", "end_date__gte", parse_date),
            ("end_date_till", "end_date__lte", parse_date),
        )
        for param, lookup, parser in filter_bounds:
            parsed = parser(request.GET.get(param, ""))
            if parsed:
                qs = qs.filter(**{lookup: parsed})

        for param in (
            "gross_pay__gte",
            "gross_pay__lte",
            "deduction__gte",
            "deduction__lte",
            "net_pay__gte",
            "net_pay__lte",
        ):
            val = request.GET.get(param)
            if val not in (None, ""):
                qs = qs.filter(**{param: val})

        return qs.select_related("employee_id").order_by(
            "employee_id__employee_last_name",
            "employee_id__employee_first_name",
            "start_date",
            "id",
        )

    def _deduction_rule_map_for_summary(payslip_list):
        from payroll.models.models import Deduction

        deduction_ids = set()
        for ps in payslip_list:
            ph = getattr(ps, "pay_head_data", None) or {}
            for key in (
                "basic_pay_deductions",
                "gross_pay_deductions",
                "pretax_deductions",
                "post_tax_deductions",
                "tax_deductions",
                "net_deductions",
            ):
                for item in ph.get(key) or []:
                    did = item.get("deduction_id")
                    if did:
                        deduction_ids.add(did)
        if not deduction_ids:
            return {}
        return {
            row["id"]: row
            for row in Deduction.objects.filter(id__in=deduction_ids).values(
                "id",
                "title",
                "rate",
                "employer_rate",
                "has_max_limit",
                "maximum_amount",
                "based_on",
                "tax_reporting_type",
            )
        }

    def _deduction_type_map_for_payslips(payslip_list):
        return {
            did: rule.get("tax_reporting_type")
            for did, rule in _deduction_rule_map_for_summary(payslip_list).items()
        }

    def _ytd_payslips_for_summary(request, period_payslips, ytd_year, ytd_cutoff):
        if not hasattr(period_payslips, "model"):
            return [
                ps
                for ps in period_payslips
                if getattr(ps, "start_date", None)
                and ps.start_date.year == ytd_year
                and (getattr(ps, "end_date", None) or ps.start_date) <= ytd_cutoff
            ]

        if request.user.has_perm("payroll.view_payslip"):
            qs = Payslip.objects.all()
        else:
            qs = Payslip.objects.filter(employee_id__employee_user_id=request.user)

        selected_company = request.session.get("selected_company")
        if selected_company and selected_company != "all":
            qs = qs.filter(
                employee_id__employee_work_info__company_id=selected_company
            )

        if employee_id := [eid for eid in request.GET.getlist("employee_id") if eid]:
            qs = qs.filter(employee_id__id__in=employee_id)
        if status := request.GET.get("status"):
            qs = qs.filter(status=status)

        qs = qs.filter(start_date__year=ytd_year, start_date__lte=ytd_cutoff)
        return list(
            qs.select_related("employee_id").order_by(
                "employee_id__employee_last_name",
                "employee_id__employee_first_name",
                "start_date",
                "id",
            )
        )

    def _aggregate_payroll_summary(payslip_list, deduction_type_map):
        from collections import OrderedDict
        from payroll.methods.tax_reporting import classify_tax_reporting_type

        employee_map = OrderedDict()
        emp_deduction_breakdown = OrderedDict()
        employer_tax_breakdown = OrderedDict()

        totals = {
            "employee_count": 0,
            "payslip_count": 0,
            "basic_pay": 0.0,
            "allowances": 0.0,
            "gross_pay": 0.0,
            "pretax_benefits": 0.0,
            "post_tax_other": 0.0,
            "loss_of_pay": 0.0,
            "fit": 0.0,
            "ee_ss": 0.0,
            "ee_med": 0.0,
            "ca_pit": 0.0,
            "ca_sdi": 0.0,
            "ee_other_tax": 0.0,
            "employee_taxes": 0.0,
            "other_deductions": 0.0,
            "employee_deductions": 0.0,
            "net_pay": 0.0,
            "er_ss": 0.0,
            "er_med": 0.0,
            "futa": 0.0,
            "ca_ui": 0.0,
            "ca_ett": 0.0,
            "er_other": 0.0,
            "employer_taxes": 0.0,
            "total_payroll_cost": 0.0,
        }

        er_capable_keys = {
            "pretax_deductions",
            "post_tax_deductions",
            "tax_deductions",
            "net_deductions",
        }
        all_ded_keys = (
            "basic_pay_deductions",
            "gross_pay_deductions",
            "pretax_deductions",
            "post_tax_deductions",
            "tax_deductions",
            "net_deductions",
        )
        ee_tax_field_map = {
            "FIT": "fit",
            "FICA_SS": "ee_ss",
            "FICA_MED": "ee_med",
            "CA_PIT": "ca_pit",
            "CA_SDI": "ca_sdi",
        }
        er_tax_field_map = {
            "FICA_SS": "er_ss",
            "FICA_MED": "er_med",
            "FUTA": "futa",
            "CA_UI": "ca_ui",
            "CA_ETT": "ca_ett",
        }

        for ps in payslip_list:
            ph = getattr(ps, "pay_head_data", None) or {}
            basic_pay = float(ps.basic_pay or 0.0)
            gross_pay = float(ps.gross_pay or 0.0)
            deductions = float(ps.deduction or 0.0)
            net_pay = float(ps.net_pay or 0.0)
            allowances_total = sum(
                float(a.get("amount") or 0.0) for a in (ph.get("allowances") or [])
            )

            ps_vals = {
                "fit": 0.0,
                "ee_ss": 0.0,
                "ee_med": 0.0,
                "ca_pit": 0.0,
                "ca_sdi": 0.0,
                "ee_other_tax": 0.0,
                "pretax_benefits": 0.0,
                "post_tax_other": 0.0,
                "loss_of_pay": 0.0,
                "er_ss": 0.0,
                "er_med": 0.0,
                "futa": 0.0,
                "ca_ui": 0.0,
                "ca_ett": 0.0,
                "er_other": 0.0,
            }

            federal_tax = float(ph.get("federal_tax") or 0.0)
            if federal_tax > 0:
                ps_vals["fit"] += federal_tax
                emp_deduction_breakdown["Federal Tax"] = round(
                    emp_deduction_breakdown.get("Federal Tax", 0.0) + federal_tax, 2
                )

            loss_of_pay = float(ph.get("loss_of_pay") or 0.0)
            if loss_of_pay > 0:
                ps_vals["loss_of_pay"] += loss_of_pay
                emp_deduction_breakdown["Loss of Pay"] = round(
                    emp_deduction_breakdown.get("Loss of Pay", 0.0) + loss_of_pay, 2
                )

            for list_key in all_ded_keys:
                for d_item in ph.get(list_key) or []:
                    title = d_item.get("title") or "Deduction"
                    rep_type = classify_tax_reporting_type(
                        title, deduction_type_map.get(d_item.get("deduction_id"))
                    )
                    amt = float(d_item.get("amount") or 0.0)
                    if amt > 0:
                        emp_deduction_breakdown[title] = round(
                            emp_deduction_breakdown.get(title, 0.0) + amt, 2
                        )
                        if rep_type in ee_tax_field_map:
                            ps_vals[ee_tax_field_map[rep_type]] += amt
                        elif list_key == "tax_deductions":
                            ps_vals["ee_other_tax"] += amt
                        elif list_key == "pretax_deductions":
                            ps_vals["pretax_benefits"] += amt
                        else:
                            ps_vals["post_tax_other"] += amt

                    if list_key in er_capable_keys:
                        er_amt = float(d_item.get("employer_contribution_amount") or 0.0)
                        if er_amt > 0:
                            er_title = d_item.get("title") or "Other Employer Tax"
                            employer_tax_breakdown[er_title] = round(
                                employer_tax_breakdown.get(er_title, 0.0) + er_amt, 2
                            )
                            er_field = er_tax_field_map.get(rep_type, "er_other")
                            ps_vals[er_field] += er_amt

            ps_ee_taxes = (
                ps_vals["fit"]
                + ps_vals["ee_ss"]
                + ps_vals["ee_med"]
                + ps_vals["ca_pit"]
                + ps_vals["ca_sdi"]
                + ps_vals["ee_other_tax"]
            )
            ps_other_ded = (
                ps_vals["pretax_benefits"]
                + ps_vals["post_tax_other"]
                + ps_vals["loss_of_pay"]
                + ps_vals["ee_other_tax"]
            )
            ps_er_total = (
                ps_vals["er_ss"]
                + ps_vals["er_med"]
                + ps_vals["futa"]
                + ps_vals["ca_ui"]
                + ps_vals["ca_ett"]
                + ps_vals["er_other"]
            )

            emp = ps.employee_id
            emp_id = emp.id
            if emp_id not in employee_map:
                employee_map[emp_id] = {
                    "employee_id": emp_id,
                    "employee_name": emp.get_full_name(),
                    "badge_id": getattr(emp, "badge_id", "") or "",
                    "payslip_count": 0,
                    "basic_pay": 0.0,
                    "allowances": 0.0,
                    "gross_pay": 0.0,
                    "fit": 0.0,
                    "ee_ss": 0.0,
                    "ee_med": 0.0,
                    "ca_pit": 0.0,
                    "ca_sdi": 0.0,
                    "other_deductions": 0.0,
                    "deductions": 0.0,
                    "net_pay": 0.0,
                    "er_ss": 0.0,
                    "er_med": 0.0,
                    "futa": 0.0,
                    "ca_ui": 0.0,
                    "ca_ett": 0.0,
                    "er_other": 0.0,
                    "employer_taxes": 0.0,
                    "total_cost": 0.0,
                    "ytd_gross_pay": 0.0,
                    "ytd_net_pay": 0.0,
                }
            erow = employee_map[emp_id]
            erow["payslip_count"] += 1
            erow["basic_pay"] = round(erow["basic_pay"] + basic_pay, 2)
            erow["allowances"] = round(erow["allowances"] + allowances_total, 2)
            erow["gross_pay"] = round(erow["gross_pay"] + gross_pay, 2)
            erow["fit"] = round(erow["fit"] + ps_vals["fit"], 2)
            erow["ee_ss"] = round(erow["ee_ss"] + ps_vals["ee_ss"], 2)
            erow["ee_med"] = round(erow["ee_med"] + ps_vals["ee_med"], 2)
            erow["ca_pit"] = round(erow["ca_pit"] + ps_vals["ca_pit"], 2)
            erow["ca_sdi"] = round(erow["ca_sdi"] + ps_vals["ca_sdi"], 2)
            erow["other_deductions"] = round(erow["other_deductions"] + ps_other_ded, 2)
            erow["deductions"] = round(erow["deductions"] + deductions, 2)
            erow["net_pay"] = round(erow["net_pay"] + net_pay, 2)
            erow["er_ss"] = round(erow["er_ss"] + ps_vals["er_ss"], 2)
            erow["er_med"] = round(erow["er_med"] + ps_vals["er_med"], 2)
            erow["futa"] = round(erow["futa"] + ps_vals["futa"], 2)
            erow["ca_ui"] = round(erow["ca_ui"] + ps_vals["ca_ui"], 2)
            erow["ca_ett"] = round(erow["ca_ett"] + ps_vals["ca_ett"], 2)
            erow["er_other"] = round(erow["er_other"] + ps_vals["er_other"], 2)
            erow["employer_taxes"] = round(erow["employer_taxes"] + ps_er_total, 2)
            erow["total_cost"] = round(erow["gross_pay"] + erow["employer_taxes"], 2)

            totals["payslip_count"] += 1
            totals["basic_pay"] = round(totals["basic_pay"] + basic_pay, 2)
            totals["allowances"] = round(totals["allowances"] + allowances_total, 2)
            totals["gross_pay"] = round(totals["gross_pay"] + gross_pay, 2)
            for k in (
                "pretax_benefits",
                "post_tax_other",
                "loss_of_pay",
                "fit",
                "ee_ss",
                "ee_med",
                "ca_pit",
                "ca_sdi",
                "ee_other_tax",
                "er_ss",
                "er_med",
                "futa",
                "ca_ui",
                "ca_ett",
                "er_other",
            ):
                totals[k] = round(totals[k] + ps_vals[k], 2)
            totals["employee_taxes"] = round(totals["employee_taxes"] + ps_ee_taxes, 2)
            totals["other_deductions"] = round(totals["other_deductions"] + ps_other_ded, 2)
            totals["employee_deductions"] = round(totals["employee_deductions"] + deductions, 2)
            totals["net_pay"] = round(totals["net_pay"] + net_pay, 2)
            totals["employer_taxes"] = round(totals["employer_taxes"] + ps_er_total, 2)

        totals["employee_count"] = len(employee_map)
        totals["total_payroll_cost"] = round(
            totals["gross_pay"] + totals["employer_taxes"], 2
        )

        eftps_941_ss = round(totals["ee_ss"] + totals["er_ss"], 2)
        eftps_941_med = round(totals["ee_med"] + totals["er_med"], 2)
        eftps_941_total = round(totals["fit"] + eftps_941_ss + eftps_941_med, 2)
        eftps_total = round(eftps_941_total + totals["futa"], 2)
        ca_edd_total = round(
            totals["ca_pit"] + totals["ca_sdi"] + totals["ca_ui"] + totals["ca_ett"], 2
        )
        agency = {
            "eftps_941_fit": totals["fit"],
            "eftps_941_ss": eftps_941_ss,
            "eftps_941_med": eftps_941_med,
            "eftps_941_total": eftps_941_total,
            "eftps_940_futa": totals["futa"],
            "eftps_total": eftps_total,
            "ca_pit": totals["ca_pit"],
            "ca_sdi": totals["ca_sdi"],
            "ca_ui": totals["ca_ui"],
            "ca_ett": totals["ca_ett"],
            "ca_edd_total": ca_edd_total,
            "combined_agency_total": round(eftps_total + ca_edd_total, 2),
        }

        return {
            "totals": totals,
            "agency": agency,
            "employee_map": employee_map,
            "employee_rows": list(employee_map.values()),
            "employee_deduction_breakdown": [
                {"title": k, "amount": v} for k, v in emp_deduction_breakdown.items()
            ],
            "employer_tax_breakdown": [
                {"title": k, "amount": v} for k, v in employer_tax_breakdown.items()
            ],
        }

    def _safe_float(val, default=0.0):
        try:
            if val in (None, ""):
                return default
            return float(val)
        except (TypeError, ValueError):
            return default

    def _resolve_tax_rates_and_caps(payslip_list, deduction_rule_map, currency="$"):
        from payroll.methods.tax_reporting import classify_tax_reporting_type
        from payroll.methods.us_ca_contributions import US_CA_CONTRIBUTION_RULES_2026
        from payroll.templatetags.payrollfilters import format_accounting

        rules = US_CA_CONTRIBUTION_RULES_2026
        observed = {}
        all_ded_keys = (
            "basic_pay_deductions",
            "gross_pay_deductions",
            "pretax_deductions",
            "post_tax_deductions",
            "tax_deductions",
            "net_deductions",
        )

        for rule in (deduction_rule_map or {}).values():
            code = classify_tax_reporting_type(
                rule.get("title"), rule.get("tax_reporting_type")
            )
            if not code:
                continue
            bucket = observed.setdefault(code, {})
            if rule.get("rate") not in (None, "") and "ee_rate" not in bucket:
                rate_val = _safe_float(rule.get("rate"))
                if rate_val > 0:
                    bucket["ee_rate"] = rate_val
            if rule.get("employer_rate") not in (None, "") and "er_rate" not in bucket:
                er_val = _safe_float(rule.get("employer_rate"))
                if er_val > 0:
                    bucket["er_rate"] = er_val
            if rule.get("has_max_limit") and rule.get("maximum_amount") is not None:
                bucket.setdefault("cap_amount", _safe_float(rule.get("maximum_amount")))
            if rule.get("based_on"):
                bucket.setdefault("based_on", rule["based_on"])

        for ps in payslip_list:
            ph = getattr(ps, "pay_head_data", None) or {}
            for list_key in all_ded_keys:
                for d_item in ph.get(list_key) or []:
                    did = d_item.get("deduction_id")
                    rule = (deduction_rule_map or {}).get(did, {})
                    code = classify_tax_reporting_type(
                        d_item.get("title") or rule.get("title"),
                        rule.get("tax_reporting_type"),
                    )
                    if not code:
                        continue
                    bucket = observed.setdefault(code, {})
                    er_ps = _safe_float(d_item.get("employer_contribution_rate"), 0.0)
                    if er_ps > 0 and code not in ("CA_PIT", "CA_SDI", "FIT"):
                        bucket["er_rate"] = er_ps
                    if d_item.get("based_on") and "based_on" not in bucket:
                        bucket["based_on"] = d_item["based_on"]

        addl_med_threshold = float(rules.additional_medicare_threshold)
        addl_med_rate = float(rules.additional_medicare_rate * 100)

        specs = [
            {
                "code": "FIT",
                "label": "Federal Income Tax (FIT)",
                "authority": "Federal (EFTPS)",
                "ee_rate": None,
                "ee_rate_display": "W-4 (10%–37%)",
                "er_rate": 0.0,
                "default_cap": None,
                "default_based_on": "taxable_gross_pay",
            },
            {
                "code": "FICA_SS",
                "label": "Social Security (FICA SS)",
                "authority": "Federal (EFTPS)",
                "ee_rate": observed.get("FICA_SS", {}).get(
                    "ee_rate", float(rules.social_security_rate * 100)
                ),
                "er_rate": observed.get("FICA_SS", {}).get(
                    "er_rate", float(rules.social_security_rate * 100)
                ),
                "default_cap": float(rules.social_security_wage_cap),
                "default_based_on": "gross_pay",
            },
            {
                "code": "FICA_MED",
                "label": "Medicare (FICA Med)",
                "authority": "Federal (EFTPS)",
                "ee_rate": observed.get("FICA_MED", {}).get(
                    "ee_rate", float(rules.medicare_rate * 100)
                ),
                "er_rate": observed.get("FICA_MED", {}).get(
                    "er_rate", float(rules.medicare_rate * 100)
                ),
                "default_cap": None,
                "default_based_on": "gross_pay",
            },
            {
                "code": "FUTA",
                "label": "Federal Unemployment (FUTA)",
                "authority": "Federal (EFTPS)",
                "ee_rate": 0.0,
                "er_rate": observed.get("FUTA", {}).get("er_rate", 0.6),
                "default_cap": float(rules.futa_wage_cap),
                "default_based_on": "gross_pay",
            },
            {
                "code": "CA_PIT",
                "label": "CA Personal Income Tax (PIT)",
                "authority": "California (EDD)",
                "ee_rate": None,
                "ee_rate_display": "DE 4 (1.1%–14.63%)",
                "er_rate": 0.0,
                "default_cap": None,
                "default_based_on": "taxable_gross_pay",
            },
            {
                "code": "CA_SDI",
                "label": "CA State Disability Ins. (SDI)",
                "authority": "California (EDD)",
                "ee_rate": observed.get("CA_SDI", {}).get(
                    "ee_rate", float(rules.ca_sdi_rate * 100)
                ),
                "er_rate": 0.0,
                "default_cap": (
                    float(rules.ca_sdi_wage_cap)
                    if rules.ca_sdi_wage_cap is not None
                    else None
                ),
                "default_based_on": "gross_pay",
            },
            {
                "code": "CA_UI",
                "label": "CA Unemployment Ins. (CA UI)",
                "authority": "California (EDD)",
                "ee_rate": 0.0,
                "er_rate": observed.get("CA_UI", {}).get("er_rate", 3.4),
                "default_cap": float(rules.ca_ui_wage_cap),
                "default_based_on": "gross_pay",
            },
            {
                "code": "CA_ETT",
                "label": "CA Employment Training (ETT)",
                "authority": "California (EDD)",
                "ee_rate": 0.0,
                "er_rate": observed.get("CA_ETT", {}).get("er_rate", 0.1),
                "default_cap": float(rules.ca_ett_wage_cap),
                "default_based_on": "gross_pay",
            },
        ]

        resolved = {}
        for spec in specs:
            code = spec["code"]
            obs = observed.get(code, {})
            cap_amount = obs.get("cap_amount", spec["default_cap"])
            ee_rate = spec["ee_rate"]
            er_rate = spec["er_rate"]
            ee_disp = spec.get("ee_rate_display")
            if ee_disp is None:
                ee_disp = f"{ee_rate:.2f}%"
                if code == "FICA_MED":
                    ee_disp = f"{ee_rate:.2f}% (+{addl_med_rate:.2f}%)"
            er_disp = f"{er_rate:.2f}%"

            if cap_amount is not None:
                cap_display = format_accounting(cap_amount, currency)
            elif code == "FICA_MED":
                cap_display = (
                    f"Uncapped ({format_accounting(addl_med_threshold, currency)} Add'l)"
                )
            else:
                cap_display = "Uncapped"

            if code in ("FIT", "CA_PIT"):
                combined_rate_display = ee_disp
            elif ee_rate and er_rate:
                combined_rate_display = f"{ee_rate:.2f}% EE / {er_rate:.2f}% ER"
            elif ee_rate:
                combined_rate_display = f"{ee_rate:.2f}% EE"
            elif er_rate:
                combined_rate_display = f"{er_rate:.2f}% ER"
            else:
                combined_rate_display = "0.00%"

            resolved[code] = {
                "code": code,
                "label": spec["label"],
                "authority": spec["authority"],
                "ee_rate": ee_rate,
                "er_rate": er_rate,
                "ee_rate_display": ee_disp,
                "er_rate_display": er_disp,
                "combined_rate_display": combined_rate_display,
                "cap_amount": cap_amount,
                "cap_display": cap_display,
                "based_on": obs.get("based_on", spec["default_based_on"]),
                "addl_threshold": addl_med_threshold if code == "FICA_MED" else None,
            }

        return resolved

    def _build_tax_phaseout_summary(
        ytd_list, period_employee_rows, rate_specs, currency="$"
    ):
        from collections import OrderedDict
        from payroll.methods.tax_reporting import taxable_gross_from_pay_head
        from payroll.templatetags.payrollfilters import format_accounting

        emp_wages = OrderedDict()
        for row in period_employee_rows:
            emp_wages[row["employee_id"]] = {
                "employee_id": row["employee_id"],
                "employee_name": row["employee_name"],
                "badge_id": row.get("badge_id", ""),
                "gross_pay": 0.0,
                "basic_pay": 0.0,
                "taxable_gross_pay": 0.0,
            }

        for ps in ytd_list:
            emp = ps.employee_id
            emp_id = emp.id
            if emp_id not in emp_wages:
                emp_wages[emp_id] = {
                    "employee_id": emp_id,
                    "employee_name": emp.get_full_name(),
                    "badge_id": getattr(emp, "badge_id", "") or "",
                    "gross_pay": 0.0,
                    "basic_pay": 0.0,
                    "taxable_gross_pay": 0.0,
                }
            ph = getattr(ps, "pay_head_data", None) or {}
            gross = _safe_float(ps.gross_pay)
            basic = _safe_float(ps.basic_pay)
            taxable_gross = _safe_float(taxable_gross_from_pay_head(ph, gross), gross)
            ew = emp_wages[emp_id]
            ew["gross_pay"] = round(ew["gross_pay"] + gross, 2)
            ew["basic_pay"] = round(ew["basic_pay"] + basic, 2)
            ew["taxable_gross_pay"] = round(ew["taxable_gross_pay"] + taxable_gross, 2)

        def _subject_for_emp(ew, based_on):
            if based_on == "basic_pay":
                return ew["basic_pay"]
            if based_on == "taxable_gross_pay":
                return ew["taxable_gross_pay"]
            return ew["gross_pay"]

        tax_rate_phaseout_rows = []
        for code in (
            "FIT",
            "FICA_SS",
            "FICA_MED",
            "FUTA",
            "CA_PIT",
            "CA_SDI",
            "CA_UI",
            "CA_ETT",
        ):
            spec = rate_specs[code]
            cap = spec["cap_amount"]
            based_on = spec["based_on"]
            subject_total = 0.0
            taxable_total = 0.0
            phased_out_total = 0.0
            remaining_total = 0.0 if cap is not None else None
            addl_excess_total = 0.0

            for ew in emp_wages.values():
                subj = _subject_for_emp(ew, based_on)
                subject_total += subj
                if cap is not None:
                    taxable = min(subj, cap)
                    excess = max(0.0, subj - cap)
                    rem = max(0.0, cap - subj)
                    taxable_total += taxable
                    phased_out_total += excess
                    remaining_total += rem
                else:
                    taxable_total += subj
                    if code == "FICA_MED" and spec.get("addl_threshold"):
                        addl_excess_total += max(0.0, subj - spec["addl_threshold"])

            tax_rate_phaseout_rows.append(
                {
                    **spec,
                    "ytd_subject_wages": round(subject_total, 2),
                    "ytd_taxable_wages": round(taxable_total, 2),
                    "phased_out_wages": round(phased_out_total, 2),
                    "remaining_cap": (
                        round(remaining_total, 2)
                        if remaining_total is not None
                        else None
                    ),
                    "addl_threshold_excess": round(addl_excess_total, 2),
                }
            )

        u7_cap = rate_specs["FUTA"]["cap_amount"] or 7000.0
        u7_based_on = rate_specs["FUTA"]["based_on"]
        ss_cap = rate_specs["FICA_SS"]["cap_amount"] or 184500.0
        ss_based_on = rate_specs["FICA_SS"]["based_on"]

        employee_phaseout_rows = []
        emp_phaseout_totals = {
            "ytd_subject_wages": 0.0,
            "u7_taxable": 0.0,
            "u7_phased_out": 0.0,
            "u7_remaining": 0.0,
            "ss_taxable": 0.0,
            "ss_phased_out": 0.0,
            "ss_remaining": 0.0,
        }
        period_emp_ids = {r["employee_id"] for r in period_employee_rows}
        target_emps = [
            ew
            for eid, ew in emp_wages.items()
            if (eid in period_emp_ids or not period_emp_ids)
        ]

        for ew in target_emps:
            u7_subj = _subject_for_emp(ew, u7_based_on)
            ss_subj = _subject_for_emp(ew, ss_based_on)
            u7_taxable = round(min(u7_subj, u7_cap), 2)
            u7_phased_out = round(max(0.0, u7_subj - u7_cap), 2)
            u7_remaining = round(max(0.0, u7_cap - u7_subj), 2)
            ss_taxable = round(min(ss_subj, ss_cap), 2)
            ss_phased_out = round(max(0.0, ss_subj - ss_cap), 2)
            ss_remaining = round(max(0.0, ss_cap - ss_subj), 2)

            erow = {
                "employee_id": ew["employee_id"],
                "employee_name": ew["employee_name"],
                "badge_id": ew["badge_id"],
                "ytd_subject_wages": ew["gross_pay"],
                "u7_taxable": u7_taxable,
                "u7_phased_out": u7_phased_out,
                "u7_remaining": u7_remaining,
                "u7_status": "Capped" if u7_subj >= u7_cap else "Active",
                "ss_taxable": ss_taxable,
                "ss_phased_out": ss_phased_out,
                "ss_remaining": ss_remaining,
                "ss_status": "Capped" if ss_subj >= ss_cap else "Active",
            }
            employee_phaseout_rows.append(erow)
            emp_phaseout_totals["ytd_subject_wages"] = round(
                emp_phaseout_totals["ytd_subject_wages"] + erow["ytd_subject_wages"], 2
            )
            for k in (
                "u7_taxable",
                "u7_phased_out",
                "u7_remaining",
                "ss_taxable",
                "ss_phased_out",
                "ss_remaining",
            ):
                emp_phaseout_totals[k] = round(emp_phaseout_totals[k] + erow[k], 2)

        return {
            "tax_rate_phaseout_rows": tax_rate_phaseout_rows,
            "employee_phaseout_rows": employee_phaseout_rows,
            "employee_phaseout_totals": emp_phaseout_totals,
            "u7_cap_display": format_accounting(u7_cap, currency),
            "ss_cap_display": format_accounting(ss_cap, currency),
        }

    def _build_payroll_summary_context(request):
        import datetime
        from report.forms.year_end_tax import _company_employer_state_id

        filtered_payslips = _filtered_payslips_from_request(request)
        period_list = list(filtered_payslips)
        comp = (
            _get_selected_company(request)
            or Company.objects.filter(hq=True).first()
            or Company.objects.first()
        )

        company_name = getattr(comp, "company", "Horilla HR") if comp else "Horilla HR"
        company_address = ", ".join(
            part
            for part in [
                getattr(comp, "address", "") if comp else "",
                getattr(comp, "city", "") if comp else "",
                getattr(comp, "state", "") if comp else "",
                getattr(comp, "zip", "") if comp else "",
            ]
            if part
        )
        employer_ein = getattr(comp, "company_registration_number", "") if comp else ""
        employer_state_id = _company_employer_state_id(comp)
        currency = getattr(PayrollSettings.objects.first(), "currency_symbol", "$") or "$"

        min_start = None
        max_end = None
        for ps in period_list:
            if ps.start_date and (min_start is None or ps.start_date < min_start):
                min_start = ps.start_date
            if ps.end_date and (max_end is None or ps.end_date > max_end):
                max_end = ps.end_date

        req_start = request.GET.get("start_date_from")
        req_end = request.GET.get("end_date_till") or request.GET.get("start_date_till")
        if req_start and req_end:
            period_label = f"{req_start} to {req_end}"
        elif min_start and max_end:
            period_label = f"{min_start.isoformat()} to {max_end.isoformat()}"
        else:
            period_label = "All Periods"

        ytd_cutoff = parse_date(req_end or "") or max_end or min_start or datetime.date.today()
        ytd_year = ytd_cutoff.year
        ytd_label = f"{ytd_year}-01-01 to {ytd_cutoff.isoformat()}"

        ytd_list = _ytd_payslips_for_summary(request, filtered_payslips, ytd_year, ytd_cutoff)
        all_summary_payslips = (
            period_list if len(ytd_list) == len(period_list) else (period_list + ytd_list)
        )
        deduction_rule_map = _deduction_rule_map_for_summary(all_summary_payslips)
        deduction_type_map = {
            did: rule.get("tax_reporting_type")
            for did, rule in deduction_rule_map.items()
        }

        period_summary = _aggregate_payroll_summary(period_list, deduction_type_map)
        ytd_summary = _aggregate_payroll_summary(ytd_list, deduction_type_map)

        ytd_emp_map = ytd_summary["employee_map"]
        for row in period_summary["employee_rows"]:
            ytd_row = ytd_emp_map.get(row["employee_id"])
            if ytd_row:
                row["ytd_gross_pay"] = ytd_row["gross_pay"]
                row["ytd_net_pay"] = ytd_row["net_pay"]

        rate_specs = _resolve_tax_rates_and_caps(
            all_summary_payslips, deduction_rule_map, currency=currency
        )
        phaseout_data = _build_tax_phaseout_summary(
            ytd_list,
            period_summary["employee_rows"],
            rate_specs,
            currency=currency,
        )

        p_totals = period_summary["totals"]
        y_totals = ytd_summary["totals"]
        p_agency = period_summary["agency"]
        y_agency = ytd_summary["agency"]

        def _rate_meta(code, side="combined"):
            spec = rate_specs.get(code)
            if not spec:
                return {"rate": "—", "cap": "—"}
            if side == "ee":
                rate_str = spec["ee_rate_display"]
            elif side == "er":
                rate_str = spec["er_rate_display"]
            else:
                rate_str = spec["combined_rate_display"]
            return {"rate": rate_str, "cap": spec["cap_display"]}

        company_ledger_rows = [
            {"label": "Basic / Regular Pay", "period": p_totals["basic_pay"], "ytd": y_totals["basic_pay"], "kind": "item", "rate": "—", "cap": "—"},
            {"label": "Allowances / Additional Earnings", "period": p_totals["allowances"], "ytd": y_totals["allowances"], "kind": "item", "rate": "—", "cap": "—"},
            {"label": "Gross Pay", "period": p_totals["gross_pay"], "ytd": y_totals["gross_pay"], "kind": "subtotal", "rate": "—", "cap": "—"},
            {"label": "Pre-Tax Deductions", "period": p_totals["pretax_benefits"], "ytd": y_totals["pretax_benefits"], "kind": "item", "rate": "—", "cap": "—"},
            {"label": "Federal Income Tax Withheld (FIT)", "period": p_totals["fit"], "ytd": y_totals["fit"], "kind": "item", **_rate_meta("FIT", "ee")},
            {"label": "Social Security Tax (Employee)", "period": p_totals["ee_ss"], "ytd": y_totals["ee_ss"], "kind": "item", **_rate_meta("FICA_SS", "ee")},
            {"label": "Medicare Tax (Employee)", "period": p_totals["ee_med"], "ytd": y_totals["ee_med"], "kind": "item", **_rate_meta("FICA_MED", "ee")},
            {"label": "California PIT Withheld", "period": p_totals["ca_pit"], "ytd": y_totals["ca_pit"], "kind": "item", **_rate_meta("CA_PIT", "ee")},
            {"label": "California SDI Withheld", "period": p_totals["ca_sdi"], "ytd": y_totals["ca_sdi"], "kind": "item", **_rate_meta("CA_SDI", "ee")},
            {"label": "Post-Tax Deductions & Loss of Pay", "period": round(p_totals["post_tax_other"] + p_totals["loss_of_pay"] + p_totals["ee_other_tax"], 2), "ytd": round(y_totals["post_tax_other"] + y_totals["loss_of_pay"] + y_totals["ee_other_tax"], 2), "kind": "item", "rate": "—", "cap": "—"},
            {"label": "Total Employee Taxes & Deductions", "period": p_totals["employee_deductions"], "ytd": y_totals["employee_deductions"], "kind": "subtotal", "rate": "—", "cap": "—"},
            {"label": "Net Pay (Employee Take-Home)", "period": p_totals["net_pay"], "ytd": y_totals["net_pay"], "kind": "total", "rate": "—", "cap": "—"},
            {"label": "Social Security Tax (Employer)", "period": p_totals["er_ss"], "ytd": y_totals["er_ss"], "kind": "item", **_rate_meta("FICA_SS", "er")},
            {"label": "Medicare Tax (Employer)", "period": p_totals["er_med"], "ytd": y_totals["er_med"], "kind": "item", **_rate_meta("FICA_MED", "er")},
            {"label": "Federal Unemployment (FUTA / Form 940)", "period": p_totals["futa"], "ytd": y_totals["futa"], "kind": "item", **_rate_meta("FUTA", "er")},
            {"label": "California Unemployment (CA UI)", "period": p_totals["ca_ui"], "ytd": y_totals["ca_ui"], "kind": "item", **_rate_meta("CA_UI", "er")},
            {"label": "California Employment Training Tax (CA ETT)", "period": p_totals["ca_ett"], "ytd": y_totals["ca_ett"], "kind": "item", **_rate_meta("CA_ETT", "er")},
            {"label": "Total Employer Payroll Taxes", "period": p_totals["employer_taxes"], "ytd": y_totals["employer_taxes"], "kind": "subtotal", "rate": "—", "cap": "—"},
            {"label": "Total Payroll Cost (Gross + Employer Taxes)", "period": p_totals["total_payroll_cost"], "ytd": y_totals["total_payroll_cost"], "kind": "grand_total", "rate": "—", "cap": "—"},
        ]

        eftps_rows = [
            {"label": "Federal Income Tax Withheld (FIT)", "period": p_agency["eftps_941_fit"], "ytd": y_agency["eftps_941_fit"], "kind": "item", **_rate_meta("FIT", "ee")},
            {"label": "Social Security (Employee + Employer)", "period": p_agency["eftps_941_ss"], "ytd": y_agency["eftps_941_ss"], "kind": "item", **_rate_meta("FICA_SS", "combined")},
            {"label": "Medicare (Employee + Employer)", "period": p_agency["eftps_941_med"], "ytd": y_agency["eftps_941_med"], "kind": "item", **_rate_meta("FICA_MED", "combined")},
            {"label": "Form 941 Tax Liability Subtotal", "period": p_agency["eftps_941_total"], "ytd": y_agency["eftps_941_total"], "kind": "subtotal", "rate": "—", "cap": "—"},
            {"label": "Federal Unemployment (Form 940 / FUTA)", "period": p_agency["eftps_940_futa"], "ytd": y_agency["eftps_940_futa"], "kind": "item", **_rate_meta("FUTA", "er")},
            {"label": "Total Federal / EFTPS Tax Liability", "period": p_agency["eftps_total"], "ytd": y_agency["eftps_total"], "kind": "total", "rate": "—", "cap": "—"},
        ]

        ca_edd_rows = [
            {"label": "CA Personal Income Tax Withheld (PIT)", "period": p_agency["ca_pit"], "ytd": y_agency["ca_pit"], "kind": "item", **_rate_meta("CA_PIT", "ee")},
            {"label": "CA State Disability Insurance (SDI)", "period": p_agency["ca_sdi"], "ytd": y_agency["ca_sdi"], "kind": "item", **_rate_meta("CA_SDI", "ee")},
            {"label": "CA Unemployment Insurance (UI - Employer)", "period": p_agency["ca_ui"], "ytd": y_agency["ca_ui"], "kind": "item", **_rate_meta("CA_UI", "er")},
            {"label": "CA Employment Training Tax (ETT - Employer)", "period": p_agency["ca_ett"], "ytd": y_agency["ca_ett"], "kind": "item", **_rate_meta("CA_ETT", "er")},
            {"label": "Total California / EDD Tax Liability", "period": p_agency["ca_edd_total"], "ytd": y_agency["ca_edd_total"], "kind": "total", "rate": "—", "cap": "—"},
        ]

        return {
            "company_name": company_name,
            "company_address": company_address,
            "employer_ein": employer_ein,
            "employer_state_id": employer_state_id,
            "currency": currency,
            "period_label": period_label,
            "ytd_label": ytd_label,
            "generated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
            "totals": p_totals,
            "ytd_totals": y_totals,
            "agency": p_agency,
            "ytd_agency": y_agency,
            "company_ledger_rows": company_ledger_rows,
            "eftps_rows": eftps_rows,
            "ca_edd_rows": ca_edd_rows,
            "tax_rate_phaseout_rows": phaseout_data["tax_rate_phaseout_rows"],
            "employee_phaseout_rows": phaseout_data["employee_phaseout_rows"],
            "employee_phaseout_totals": phaseout_data["employee_phaseout_totals"],
            "u7_cap_display": phaseout_data["u7_cap_display"],
            "ss_cap_display": phaseout_data["ss_cap_display"],
            "employee_rows": period_summary["employee_rows"],
            "employee_deduction_breakdown": period_summary["employee_deduction_breakdown"],
            "employer_tax_breakdown": period_summary["employer_tax_breakdown"],
            "query_string": request.GET.urlencode(),
        }

    @login_required
    @permission_required(perm="payroll.view_payslip")
    @never_cache
    def payroll_summary(request):
        context = _build_payroll_summary_context(request)
        return render(request, "report/payroll_summary.html", context)

    @login_required
    @permission_required(perm="payroll.view_payslip")
    @never_cache
    def payroll_summary_pdf(request):
        import io
        import re
        from django.http import HttpResponse
        from django.template.loader import render_to_string
        from xhtml2pdf import pisa

        context = _build_payroll_summary_context(request)
        html_string = render_to_string("report/payroll_summary_pdf.html", context)
        pdf_buffer = io.BytesIO()
        status = pisa.CreatePDF(html_string, dest=pdf_buffer)
        if status.err:
            return HttpResponse("Error generating Payroll Summary PDF", status=500)

        safe_company = re.sub(r"[^A-Za-z0-9_-]+", "_", context["company_name"]).strip("_") or "Company"
        filename = f"Payroll_Summary_{safe_company}.pdf"
        response = HttpResponse(pdf_buffer.getvalue(), content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        return response
