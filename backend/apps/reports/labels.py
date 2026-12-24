"""Arabic and English titles of the reports, their sections, columns, metrics and values.

The report endpoints send these with each report (like ``name_ar``/``name_en`` on data rows),
so the screen and the Excel file use the same words (ADR 0013). Every key a report uses must
be here in both languages; ``test_labels`` walks every report and checks.
"""

from __future__ import annotations

from typing import Literal

Lang = Literal["ar", "en"]

LABELS: dict[str, tuple[str, str]] = {
    # --- reports -------------------------------------------------------------------------------
    "report.revenue": ("الإيراد اليومي", "Daily revenue"),
    "report.gross_margin": ("هامش ربح الأدوية والمستلزمات", "Gross margin of drugs and supplies"),
    "report.shift_variances": ("فروق الورديات", "Shift variances"),
    "report.pending_transfers": ("التحويلات المعلقة", "Pending transfers"),
    "report.adjustments": ("الخصومات والإلغاءات والاستردادات", "Discounts, cancellations, refunds"),
    "report.payer_receivables": ("مستحقات جهات التغطية", "Payer receivables"),
    "report.requested_not_invoiced": ("مطلوب غير مفوتر", "Requested, not invoiced"),
    "report.paid_not_performed": ("مدفوع غير منفذ", "Paid, not performed"),
    "report.performed_by_authorization": ("منفذ بتصريح", "Performed by authorization"),
    "report.stock_valuation": ("قيمة المخزون", "Stock valuation"),
    "report.stock_movement": ("حركة المخزون", "Stock movement"),
    "report.stock_variance": ("فروق الجرد", "Stock count variance"),
    "report.stock_expiry": ("صلاحية المخزون", "Stock expiry"),
    "report.visits": ("الزيارات", "Patient visits"),
    "report.lab_turnaround": ("زمن إنجاز المعمل وحجمه", "Lab turnaround and volume"),
    "report.doctor_statements": ("كشوف نسب الأطباء", "Doctor statements"),
    "report.doctor_statement": ("كشف نسبة الطبيب", "Doctor statement"),
    "report.operating_result": (
        "نتيجة التشغيل",
        "Operating result",
    ),
    "report.expenses": (
        "المصروفات",
        "Expenses",
    ),
    "report.supplier_debts": (
        "ديون الموردين وأعمارها",
        "Supplier debts by age",
    ),
    # --- sections ------------------------------------------------------------------------------
    "section.by_day": ("حسب اليوم", "By day"),
    "section.by_department": ("حسب القسم", "By department"),
    "section.by_doctor": ("حسب الطبيب", "By doctor"),
    "section.by_method": ("التحصيل حسب طريقة الدفع", "Collections by payment method"),
    "section.payer_payments": ("مدفوعات جهات التغطية", "Payer payments"),
    "section.shifts": ("الورديات المغلقة", "Closed shifts"),
    "section.by_cashier": ("حسب الكاشير", "By cashier"),
    "section.by_age": ("حسب العمر", "By age"),
    "section.transfers": ("التحويلات", "Transfers"),
    "section.payer_cheques": ("شيكات جهات التغطية غير المحصلة", "Payer cheques not cleared"),
    "section.discounts": ("الخصومات", "Discounts"),
    "section.credit_notes": ("الإشعارات الدائنة", "Credit notes"),
    "section.line_cancellations": ("سطور ألغيت قبل الفوترة", "Lines cancelled before billing"),
    "section.refunds": ("الاستردادات المصروفة", "Refunds paid"),
    "section.detail": ("التفاصيل", "Detail"),
    "section.by_stage": ("حسب المرحلة", "By stage"),
    "section.aging": ("أعمار المستحقات", "Aging"),
    "section.lines": ("السطور", "Lines"),
    "section.by_authorizer": ("حسب المصرح", "By authorizer"),
    "section.by_store": ("حسب المخزن", "By store"),
    "section.items": ("الأصناف", "Items"),
    "section.by_price_list": ("حسب قائمة الأسعار", "By price list"),
    "section.batches": ("التشغيلات", "Batches"),
    "section.tests": ("الفحوصات", "Tests"),
    "section.by_service": ("حسب الخدمة", "By service"),
    "section.doctor_statements": ("الكشوف", "Statements"),
    "section.result_lines": (
        "النتيجة",
        "The result",
    ),
    "section.result_by_month": (
        "حسب الشهر",
        "By month",
    ),
    "section.expenses_by_category": (
        "المصروفات حسب البند",
        "Expenses by category",
    ),
    "section.left_out": (
        "أرقام لا تدخل في النتيجة",
        "Figures not in the result",
    ),
    "section.expense_vouchers": (
        "السندات المدفوعة والمعكوسة",
        "Vouchers paid and reversed",
    ),
    "section.supplier_debts": (
        "الموردون",
        "Suppliers",
    ),
    # --- columns -------------------------------------------------------------------------------
    "column.date": ("التاريخ", "Date"),
    "column.price_list": ("قائمة الأسعار", "Price list"),
    "column.units": ("الوحدات المباعة", "Units sold"),
    "column.sales": ("المبيعات", "Sales"),
    "column.cost": ("التكلفة", "Cost"),
    "column.gross_margin": ("هامش الربح", "Gross margin"),
    "column.margin_percent": ("الهامش %", "Margin %"),
    "column.sales_without_cost": ("مبيعات بلا تكلفة مسجلة", "Sales with no recorded cost"),
    "column.department": ("القسم", "Department"),
    "column.doctor": ("الطبيب", "Doctor"),
    "column.gross": ("الإجمالي", "Gross"),
    "column.discount": ("الخصم", "Discount"),
    "column.credited": ("المسترد بإشعار دائن", "Credited"),
    "column.net": ("الصافي", "Net"),
    "column.payer_share": ("حصة الجهة", "Payer share"),
    "column.patient_share": ("حصة المريض", "Patient share"),
    "column.collected": ("المحصل المؤكد", "Collected"),
    "column.pending": ("بانتظار التحقق", "Pending"),
    "column.method": ("طريقة الدفع", "Method"),
    "column.count": ("العدد", "Count"),
    "column.confirmed": ("مؤكد", "Confirmed"),
    "column.rejected": ("مرفوض", "Rejected"),
    "column.shift": ("الوردية", "Shift"),
    "column.cashier": ("الكاشير", "Cashier"),
    "column.till": ("الصندوق", "Till"),
    "column.closed_at": ("وقت الإغلاق", "Closed at"),
    "column.expected": ("المتوقع", "Expected"),
    "column.counted": ("المعدود", "Counted"),
    "column.variance": ("الفرق", "Variance"),
    "column.reason": ("السبب", "Reason"),
    "column.note": ("ملاحظة", "Note"),
    "column.review": ("المراجعة", "Review"),
    "column.shifts": ("الورديات", "Shifts"),
    "column.short": ("عجز", "Short"),
    "column.over": ("زيادة", "Over"),
    "column.received_on": ("تاريخ الاستلام", "Received on"),
    "column.age": ("العمر بالأيام", "Age (days)"),
    "column.payment": ("رقم الدفعة", "Payment no."),
    "column.file_no": ("رقم الملف", "File no."),
    "column.patient": ("المريض", "Patient"),
    "column.bank": ("البنك", "Bank"),
    "column.reference": ("المرجع", "Reference"),
    "column.waiting_services": ("خدمات تنتظر التأكيد", "Services waiting"),
    "column.payment_state": ("حالة الدفع", "Payment"),
    "column.amount": ("المبلغ", "Amount"),
    "column.age_bucket": ("العمر", "Age"),
    "column.payer": ("الجهة", "Payer"),
    "column.user": ("المستخدم", "User"),
    "column.at": ("الوقت", "Time"),
    "column.kind": ("النوع", "Type"),
    "column.document": ("المستند", "Document"),
    "column.accrued": ("مستحق", "Accrued"),
    "column.claimed": ("مطالب به", "Claimed"),
    "column.accepted_unpaid": ("مقبول غير محصل", "Accepted, unpaid"),
    "column.rejected_unresolved": ("مرفوض غير معالج", "Rejected, unresolved"),
    "column.receivable": ("المستحق القائم", "Receivable"),
    "column.rebilled": ("محمل على المريض", "Rebilled"),
    "column.written_off": ("مشطوب", "Written off"),
    "column.days_0_30": ("0-30 يوماً", "0-30 days"),
    "column.days_31_60": ("31-60 يوماً", "31-60 days"),
    "column.days_61_90": ("61-90 يوماً", "61-90 days"),
    "column.days_over_90": ("أكثر من 90 يوماً", "Over 90 days"),
    "column.total": ("الإجمالي", "Total"),
    "column.ordered_at": ("وقت الطلب", "Ordered at"),
    "column.visit": ("الزيارة", "Visit"),
    "column.service": ("الخدمة", "Service"),
    "column.quantity": ("الكمية", "Qty"),
    "column.ordered_by": ("طلبه", "Ordered by"),
    "column.settled_at": ("وقت السداد", "Paid at"),
    "column.performed_at": ("وقت التنفيذ", "Performed at"),
    "column.authorization": ("نوع التصريح", "Authorization"),
    "column.authorized_by": ("المصرح", "Authorized by"),
    "column.performed_by": ("نفذه", "Performed by"),
    "column.billing": ("حالة الفوترة", "Billing"),
    "column.unbilled": ("غير مفوتر", "Not invoiced"),
    "column.item": ("الصنف", "Item"),
    "column.store": ("المخزن", "Store"),
    "column.unit": ("الوحدة", "Unit"),
    "column.on_hand": ("الرصيد", "On hand"),
    "column.held": ("منه موقوف", "Of it on hold"),
    "column.batches": ("التشغيلات", "Batches"),
    "column.nearest_expiry": ("أقرب انتهاء", "Nearest expiry"),
    "column.value": ("القيمة", "Value"),
    "column.items": ("الأصناف", "Items"),
    "column.opening": ("رصيد أول المدة", "Opening"),
    "column.receipts": ("استلام", "Received"),
    "column.dispensed": ("مصروف", "Dispensed"),
    "column.returns": ("مرتجع", "Returned"),
    "column.adjustments": ("تسويات", "Adjustments"),
    "column.count_corrections": ("تصحيح جرد", "Count corrections"),
    "column.transfers": ("تحويلات", "Transfers"),
    "column.closing": ("رصيد آخر المدة", "Closing"),
    "column.received_value": ("قيمة المستلم", "Received value"),
    "column.dispensed_value": ("قيمة المصروف", "Dispensed value"),
    "column.posted_at": ("وقت الترحيل", "Posted at"),
    "column.batch": ("التشغيلة", "Batch"),
    "column.book": ("الدفتري", "Book"),
    "column.difference": ("الفرق", "Difference"),
    "column.counted_by": ("عدّه", "Counted by"),
    "column.expiry_date": ("تاريخ الانتهاء", "Expiry date"),
    "column.days_left": ("الأيام المتبقية", "Days left"),
    "column.new": ("جديد", "New"),
    "column.follow_up": ("مراجعة", "Follow-up"),
    "column.emergency": ("طوارئ", "Emergency"),
    "column.other": ("أخرى", "Other"),
    "column.cancelled": ("ملغاة", "Cancelled"),
    "column.test": ("الرمز", "Code"),
    "column.name": ("الفحص", "Test"),
    "column.target": ("الهدف بالدقائق", "Target (min)"),
    "column.ordered": ("مطلوب", "Ordered"),
    "column.performed": ("منفذ", "Performed"),
    "column.completed": ("مكتمل", "Completed"),
    "column.median": ("الوسيط بالدقائق", "Median (min)"),
    "column.p90": ("المئين 90 بالدقائق", "90th pct (min)"),
    "column.maximum": ("الأقصى بالدقائق", "Max (min)"),
    "column.within_target": ("ضمن الهدف %", "Within target %"),
    "column.open_overdue": ("متأخر الآن", "Overdue now"),
    "column.status": ("الحالة", "Status"),
    "column.month": ("الشهر", "Month"),
    "column.statements": ("الكشوف", "Statements"),
    "column.share": ("نسبة الطبيب", "Doctor's share"),
    "column.amount_due": ("المستحق عن الكشف", "Due on the statement"),
    "column.owed_now": ("المستحق للطبيب الآن", "Owed to the doctor now"),
    "column.result_line": (
        "البند",
        "Item",
    ),
    "column.revenue_percent": (
        "% من الإيراد",
        "% of revenue",
    ),
    "column.expense_percent": (
        "% من المصروفات",
        "% of expenses",
    ),
    "column.expense_category": (
        "بند المصروف",
        "Expense category",
    ),
    "column.billed": (
        "الإيراد",
        "Revenue",
    ),
    "column.goods_cost": (
        "تكلفة البضاعة",
        "Cost of goods",
    ),
    "column.doctor_shares": (
        "نسب الأطباء",
        "Doctor shares",
    ),
    "column.expenses": (
        "المصروفات",
        "Expenses",
    ),
    "column.losses": (
        "مرفوضات وعجز أدراج",
        "Rejections and drawer shortages",
    ),
    "column.operating_result": (
        "نتيجة التشغيل",
        "Operating result",
    ),
    "column.voucher_no": (
        "رقم السند",
        "Voucher",
    ),
    "column.payee": (
        "المستلم",
        "Paid to",
    ),
    "column.description": (
        "البيان",
        "Description",
    ),
    "column.paid_from": (
        "من أين دُفع",
        "Paid from",
    ),
    "column.requested_by": (
        "طلبه",
        "Requested by",
    ),
    "column.approved_by": (
        "اعتمده",
        "Approved by",
    ),
    "column.supplier": (
        "المورد",
        "Supplier",
    ),
    "column.phone": (
        "الهاتف",
        "Phone",
    ),
    "column.owed": (
        "المستحق له",
        "Owed",
    ),
    "column.advance": (
        "رصيد مقدم لديه",
        "Advance with them",
    ),
    "column.supplier_balance": (
        "الصافي",
        "Balance",
    ),
    "column.oldest_days": (
        "أقدم دين (يوم)",
        "Oldest debt (days)",
    ),
    "column.statement_no": ("رقم الكشف", "Statement no."),
    "column.lines": ("السطور", "Lines"),
    "column.carried_in": ("مرحل من كشف سابق", "Carried in"),
    "column.statement_net": ("صافي الكشف", "Statement net"),
    "column.performed_on": ("تاريخ التنفيذ", "Performed on"),
    "column.invoice_no": ("رقم الفاتورة", "Invoice no."),
    "column.share_base": ("المبلغ المحسوبة منه", "Share taken from"),
    "column.share_total": ("النسبة حتى الآن", "Share so far"),
    "column.share_before": ("في كشوف سابقة", "On earlier statements"),
    "column.changes_statement": ("تعديل على الكشف", "Changes statement"),
    # --- metrics -------------------------------------------------------------------------------
    "metric.gross": ("إجمالي المفوتر", "Gross billed"),
    "metric.discount": ("الخصومات", "Discounts"),
    "metric.credited": ("إشعارات دائنة", "Credit notes"),
    "metric.margin_sales": ("المبيعات المصروفة", "Sales of items given"),
    "metric.margin_cost": ("تكلفة الأصناف المصروفة", "Cost of items given"),
    "metric.gross_margin": ("هامش الربح", "Gross margin"),
    "metric.margin_percent": ("نسبة الهامش من المبيعات", "Margin as % of sales"),
    "metric.sales_without_cost": ("مبيعات بلا تكلفة مسجلة", "Sales with no recorded cost"),
    "metric.cost_not_billed": ("تكلفة صُرفت ولم تفوتر بعد", "Cost given, not billed yet"),
    "metric.net_revenue": ("صافي الإيراد", "Net revenue"),
    "metric.payer_share": ("حصة الجهات (مستحق)", "Payer share (receivable)"),
    "metric.patient_share": ("حصة المرضى", "Patient share"),
    "metric.collected": ("المحصل المؤكد", "Confirmed collection"),
    "metric.cash": ("نقداً", "Cash"),
    "metric.bank_confirmed": ("تحويلات مؤكدة", "Confirmed transfers"),
    "metric.pending_transfers": ("تحويلات بانتظار التحقق", "Transfers pending verification"),
    "metric.rejected_transfers": ("تحويلات مرفوضة", "Rejected transfers"),
    "metric.credit_used": ("من رصيد المرضى", "Paid from patient credit"),
    "metric.shifts": ("الورديات المغلقة", "Closed shifts"),
    "metric.short": ("إجمالي العجز", "Total short"),
    "metric.over": ("إجمالي الزيادة", "Total over"),
    "metric.net_variance": ("صافي الفروق", "Net variance"),
    "metric.unreviewed": ("فروق لم تراجع", "Variances not reviewed"),
    "metric.pending_total": ("إجمالي المعلق", "Pending total"),
    "metric.pending_count": ("عدد التحويلات المعلقة", "Pending transfers"),
    "metric.oldest_age": ("أقدم عمر بالأيام", "Oldest (days)"),
    "metric.cheques_pending": ("شيكات جهات غير محصلة", "Payer cheques not cleared"),
    "metric.discounts": ("الخصومات", "Discounts"),
    "metric.credit_notes": ("الإشعارات الدائنة", "Credit notes"),
    "metric.refunds": ("الاستردادات", "Refunds"),
    "metric.cancellations": ("إلغاءات قبل الفوترة", "Cancelled before billing"),
    "metric.receivable": ("المستحق القائم", "Outstanding receivable"),
    "metric.claimed": ("مطالب به", "Claimed"),
    "metric.written_off": ("مشطوب", "Written off"),
    "metric.lines": ("السطور", "Lines"),
    "metric.awaiting_confirmation": (
        "خدمات بانتظار تأكيد التحويل",
        "Services waiting for transfer confirmation",
    ),
    "metric.amount": ("القيمة", "Value"),
    "metric.unbilled": ("لم تفوتر بعد", "Not invoiced yet"),
    "metric.stock_value": ("قيمة المخزون", "Stock value"),
    "metric.items": ("الأصناف", "Items"),
    "metric.batches": ("التشغيلات", "Batches"),
    "metric.expired_value": ("قيمة المنتهي", "Expired value"),
    "metric.held_value": ("قيمة الموقوف", "Value on hold"),
    "metric.expiring_value": ("قيمة ما ينتهي خلال المدة", "Expiring value"),
    "metric.received_value": ("قيمة المستلم", "Received value"),
    "metric.dispensed_value": ("قيمة المصروف", "Dispensed value"),
    "metric.items_moved": ("أصناف تحركت", "Items moved"),
    "metric.shortage_value": ("قيمة العجز", "Shortage value"),
    "metric.surplus_value": ("قيمة الزيادة", "Surplus value"),
    "metric.net_value": ("صافي الفرق", "Net difference"),
    "metric.visits": ("الزيارات", "Visits"),
    "metric.new": ("جديدة", "New"),
    "metric.follow_up": ("مراجعات", "Follow-ups"),
    "metric.emergency": ("طوارئ", "Emergency"),
    "metric.patients": ("مرضى مختلفون", "Distinct patients"),
    "metric.completed": ("فحوصات مكتملة", "Completed tests"),
    "metric.median": ("الوسيط بالدقائق", "Median (min)"),
    "metric.within_target": ("ضمن الهدف", "Within target"),
    "metric.open_overdue": ("متأخرة الآن", "Overdue now"),
    "metric.collected_today": ("المحصل المؤكد اليوم", "Confirmed collection today"),
    "metric.cash_today": ("نقداً اليوم", "Cash today"),
    "metric.bank_today": ("تحويلات مؤكدة اليوم", "Confirmed transfers today"),
    "metric.net_revenue_today": ("صافي إيراد اليوم", "Net revenue today"),
    "metric.queue_waiting": ("في الانتظار", "Waiting in queue"),
    "metric.with_doctor": ("مع الطبيب", "With the doctor"),
    "metric.visits_today": ("زيارات اليوم", "Visits today"),
    "metric.open_shifts": ("ورديات مفتوحة", "Open shifts"),
    "metric.oldest_pending_age": ("أقدم تحويل معلق بالأيام", "Oldest pending transfer (days)"),
    "metric.doctor_shares": ("نسب معتمدة", "Approved shares"),
    "metric.doctor_shares_due": ("المستحق عن الكشوف", "Due on the statements"),
    "metric.doctor_shares_owed": ("المستحق لهم الآن", "Owed to them now"),
    "metric.doctor_drafts": ("كشوف تنتظر الاعتماد", "Drafts to approve"),
    "metric.statement_doctor": ("الطبيب", "Doctor"),
    "metric.statement_no": ("رقم الكشف", "Statement no."),
    "metric.statement_status": ("الحالة", "Status"),
    "metric.lines_total": ("نسب هذا الكشف", "Shares on this statement"),
    "metric.carried_in": ("مرحل من كشف سابق", "Carried in"),
    "metric.statement_net": ("الصافي", "Net"),
    "metric.amount_due": ("المستحق للطبيب", "Due to the doctor"),
    "metric.result_revenue": (
        "الإيراد",
        "Revenue",
    ),
    "metric.result_spent": (
        "التكاليف والمصروفات",
        "Costs and expenses",
    ),
    "metric.operating_result": (
        "نتيجة التشغيل",
        "Operating result",
    ),
    "metric.result_percent": (
        "النتيجة من الإيراد",
        "Result as % of revenue",
    ),
    "metric.expenses_total": (
        "صافي المصروفات",
        "Net expenses",
    ),
    "metric.suppliers_owed": (
        "المستحق للموردين",
        "Owed to suppliers",
    ),
    "metric.suppliers_owed_old": (
        "ديون أقدم من 60 يوماً",
        "Debts older than 60 days",
    ),
    "metric.suppliers_advance": (
        "أرصدة مقدمة لديهم",
        "Advances with them",
    ),
    "metric.carried_out": ("مرحل للكشف التالي", "Carried to the next statement"),
    # --- values --------------------------------------------------------------------------------
    "method.cash": ("نقد", "Cash"),
    "method.bank_transfer": ("تحويل بنكي", "Bank transfer"),
    "method.qr": ("دفع QR", "QR payment"),
    "method.card": ("بطاقة", "Card"),
    "method.patient_credit": ("رصيد المريض", "Patient credit"),
    "method.refund_returned": ("تحويل أعاده البنك", "Transfer returned by the bank"),
    "payer_method.bank_transfer": ("تحويل بنكي", "Bank transfer"),
    "payer_method.cheque": ("شيك", "Cheque"),
    "payer_method.cash": ("نقد", "Cash"),
    "review.approved": ("معتمدة", "Signed off"),
    "review.flagged": ("للمتابعة", "Flagged"),
    "review.none": ("لم تراجع", "Not reviewed"),
    "bucket.age_0_1": ("0-1 يوم", "0-1 days"),
    "bucket.age_2_3": ("2-3 أيام", "2-3 days"),
    "bucket.age_4_7": ("4-7 أيام", "4-7 days"),
    "bucket.age_8_30": ("8-30 يوماً", "8-30 days"),
    "bucket.age_over_30": ("أكثر من 30 يوماً", "Over 30 days"),
    "adjustment.discount": ("خصم", "Discount"),
    "adjustment.credit_note": ("إشعار دائن", "Credit note"),
    "adjustment.line_cancellation": ("إلغاء سطر", "Line cancelled"),
    "adjustment.refund": ("استرداد", "Refund"),
    "adjustment.refund_returned": ("عودة تحويل استرداد", "Refund transfer returned"),
    "authorization.insurance_approval": ("موافقة جهة التغطية", "Payer approval"),
    "authorization.emergency": ("طوارئ", "Emergency"),
    "authorization.credit_account": ("حساب آجل معتمد", "Approved credit account"),
    "authorization.other": ("أخرى", "Other"),
    "payment_state.accepted": ("مدفوع", "Paid"),
    "payment_state.waiting": ("بانتظار تأكيد التحويل", "Waiting for transfer confirmation"),
    "billing.unbilled": ("غير مفوتر", "Not invoiced"),
    "billing.invoiced": ("مفوتر", "Invoiced"),
    "billing.settled": ("مدفوع", "Paid"),
    "billing.credited": ("مسترد", "Credited"),
    "none.department": ("بدون قسم", "No department"),
    "none.doctor": ("بدون طبيب", "No doctor"),
    "none.user": ("غير محدد", "Not recorded"),
    "none.reason": ("بدون سبب", "No reason"),
    "none.till": ("بدون صندوق", "No till"),
    "none.bank": ("بدون بنك", "No bank"),
    "doctor_statement.draft": ("مسودة", "Draft"),
    "doctor_statement.approved": ("معتمد", "Approved"),
    "result.revenue": (
        "الإيراد المفوتر الصافي",
        "Net billed revenue",
    ),
    "result.cost_of_goods": (
        "ناقصاً: تكلفة البضاعة المصروفة",
        "Less: cost of goods given",
    ),
    "result.gross_result": (
        "بعد تكلفة البضاعة",
        "After the cost of goods",
    ),
    "result.doctor_shares": (
        "ناقصاً: نسب الأطباء المعتمدة",
        "Less: approved doctor shares",
    ),
    "result.expenses": (
        "ناقصاً: المصروفات المدفوعة",
        "Less: expenses paid",
    ),
    "result.write_offs": (
        "ناقصاً: مرفوضات جهات التغطية المشطوبة",
        "Less: payer rejections written off",
    ),
    "result.cash_short": (
        "ناقصاً: عجز الأدراج بعد الزيادات",
        "Less: drawer shortages net of overages",
    ),
    "result.operating_result": (
        "نتيجة التشغيل",
        "Operating result",
    ),
    "left_out.goods_lost": (
        "بضاعة تالفة أو منتهية أو مفقودة أو ناقصة في الجرد (بالتكلفة)",
        "Stock damaged, expired, lost or short in a count (at cost)",
    ),
    "left_out.cost_not_billed": (
        "تكلفة بضاعة صُرفت ولم تُفوتر بعد (ضمن تكلفة البضاعة أعلاه)",
        "Cost of goods given and not billed yet (inside the cost of goods above)",
    ),
    "left_out.sales_without_cost": (
        "مبيعات أصناف بلا تكلفة مسجلة (إيرادها محسوب وتكلفتها غير معروفة)",
        "Sales of items with no recorded cost (counted as revenue, their cost unknown)",
    ),
    "left_out.draft_shares": (
        "نسب أطباء في كشوف لم تُعتمد بعد",
        "Doctor shares on statements not approved yet",
    ),
    "left_out.goods_bought": (
        "بضاعة وردت من الموردين ناقصاً المرتجع",
        "Goods received from suppliers less returns",
    ),
    "left_out.suppliers_paid": (
        "مدفوع للموردين ناقصاً المعكوس",
        "Paid to suppliers less reversals",
    ),
    "route.drawer": (
        "درج الكاشير",
        "Cashier drawer",
    ),
    "route.safe": (
        "الخزنة",
        "Safe",
    ),
    "route.bank": (
        "البنك",
        "Bank",
    ),
    # --- export --------------------------------------------------------------------------------
    "export.summary": ("الملخص", "Summary"),
    "export.period": ("الفترة", "Period"),
    "export.as_of": ("بتاريخ", "As of"),
    "export.department": ("القسم", "Department"),
    "export.user": ("المستخدم", "User"),
    "export.days": ("خلال (أيام)", "Within (days)"),
    "export.all": ("الكل", "All"),
    "export.generated_at": ("أنشئ في", "Generated at"),
    "export.totals": ("الإجمالي", "Total"),
    "export.truncated": (
        "تعرض أول {rows} سطر فقط؛ ضيّق الفترة لرؤية الباقي.",
        "Only the first {rows} rows are shown; narrow the period to see the rest.",
    ),
    "export.to": ("إلى", "to"),
    # --- notes ---------------------------------------------------------------------------------
    "note.margin_scope": (
        "المبيعات: صافي الفواتير المعتمدة بعد الخصم والإشعارات الدائنة، للوحدات التي صُرفت فقط."
        " التكلفة: تكلفة التشغيلات المصروفة فعلًا ناقص ما أُرجع.",
        "Sales are approved invoices net of discounts and credit notes, for units already given."
        " Cost is that of the batches actually given, less returns.",
    ),
    "note.margin_not_expenses": (
        "هذا ليس صافي الربح: لا يشمل المرتبات ولا الإيجار ولا الكهرباء ولا أي مصروفات أخرى، ولا"
        " المخزون المنتهي أو التالف أو المفقود، ولا إيراد الخدمات الأخرى.",
        "This is not net profit: it leaves out salaries, rent, electricity and every other"
        " expense, expired, damaged or lost stock, and the income of other services.",
    ),
    "note.margin_when": (
        "الدواء المدفوع الذي لم يُصرف يُحسب عند صرفه، والإشعار الدائن أو الإرجاع يُحسب في فترة"
        " تسجيله ولا يغيّر الفترات السابقة.",
        "A paid item not yet given counts when it is given. A credit note or a return counts in"
        " the period it was recorded in and never changes earlier periods.",
    ),
    "note.margin_without_cost": (
        "المبيعات من تشغيلات بلا تكلفة مسجلة تظهر وحدها ولا تدخل في الهامش.",
        "Sales from batches with no recorded cost are shown apart and are not in the margin.",
    ),
    "note.margin_payer_share": (
        "حصص جهات التغطية ضمن المبيعات وهي مستحقات لم تُقبض بعد، وما ترفضه الجهة لا يُخصم هنا.",
        "Payer shares are part of sales and are receivables, not cash; amounts a payer rejects"
        " are not taken off here.",
    ),
    "note.doctor_statements_scope": (
        "المجاميع من الكشوف المعتمدة فقط للأشهر الواقعة في الفترة، والمسودات مدرجة دون جمع.",
        "Totals come from approved statements only, of the months in the period. Drafts are"
        " listed, not added.",
    ),
    "note.doctor_statements_owed": (
        "المستحق الآن هو رصيد الطبيب في الدفتر اليوم أياً كانت الفترة، وقد يكون سالباً إذا"
        " استُردت مبالغ بعد اعتماد كشفه.",
        "Owed now is the doctor's balance in the ledger today, whatever the period. It is negative"
        " when money was given back after their statement was approved.",
    ),
    "note.result_not_statutory": (
        "هذا تقرير إداري للمالك وليس قائمة مالية نظامية: لا يشمل إهلاك الأجهزة ولا الضرائب"
        " والزكاة ولا القروض، ولا يصلح للتقديم للجهات الرسمية.",
        "This is a management guide for the owner, not a statutory financial statement: it"
        " leaves out depreciation, taxes, zakat and loans, and is not meant for the"
        " authorities.",
    ),
    "note.result_revenue": (
        "الإيراد على أساس الفوترة كما في تقرير الإيراد: الفواتير المعتمدة في الفترة ناقصاً"
        " الخصومات والإشعارات الدائنة، وتدخل فيه حصص جهات التغطية ولو لم تُقبض بعد.",
        "Revenue is as billed, the same as in the revenue report: invoices approved in the"
        " period less discounts and credit notes. Payer shares are in it even if not received"
        " yet.",
    ),
    "note.result_cost_of_goods": (
        "تكلفة البضاعة هي تكلفة ما صُرف للمرضى في الفترة ناقصاً ما أرجعوه، لا قيمة ما اشتُري."
        " لذلك لا يُحسب الشراء ولا سداد الموردين مصروفاً مرة أخرى.",
        "The cost of goods is that of what patients were given in the period less what they"
        " returned, not what was bought. So buying stock and paying suppliers are not counted"
        " again.",
    ),
    "note.result_doctor_shares": (
        "نسب الأطباء من الكشوف المعتمدة للأشهر التي تنتهي داخل الفترة، سواء دُفعت أم لا. اختر"
        " أشهراً كاملة واعتمد كشوفها حتى تكتمل النتيجة.",
        "Doctor shares come from the approved statements of the months that end in the period,"
        " paid or not. Choose whole months and approve their statements for a complete result.",
    ),
    "note.result_expenses": (
        "المصروفات تُحسب يوم دفعها، والسند المعكوس يُخصم يوم عكسه. ما لم يُسجل سنداً لا يظهر هنا.",
        "Expenses count on the day they are paid, and a reversed voucher is taken off on the"
        " day it is reversed. What has no voucher does not show here.",
    ),
    "note.result_left_out": (
        "البضاعة التالفة أو المنتهية أو المفقودة لا تُخصم من النتيجة، وتظهر قيمتها في الجدول"
        " الأخير لتؤخذ في الحسبان.",
        "Stock damaged, expired or lost is not taken off the result; the last table shows its"
        " cost so it can be weighed.",
    ),
    "note.expenses_scope": (
        "المصروفات المدفوعة في الفترة ناقصاً السندات المعكوسة فيها. سداد الموردين ونسب الأطباء"
        " ليس مصروفاً هنا.",
        "Expenses paid in the period less vouchers reversed in it. Paying suppliers and doctors"
        " is not an expense here.",
    ),
    "note.supplier_debts_scope": (
        "الأرصدة كما هي اليوم. عمر الدين من تاريخ فاتورة المورد، أو من يوم الاستلام إن لم يُكتب"
        " تاريخها. البضاعة المستلمة قبل بدء حسابات الموردين لا تظهر إلا إذا أُدخلت رصيداً"
        " افتتاحياً.",
        "Balances as they stand today. A debt's age counts from the supplier's invoice date, or"
        " the day of receipt when none was written. Goods received before the supplier accounts"
        " started show only if entered as an opening balance.",
    ),
}


def text(key: str, lang: Lang) -> str:
    """The label ``key`` in ``lang``. Raises ``KeyError`` for an unknown key."""
    ar, en = LABELS[key]
    return ar if lang == "ar" else en


def name(key: str) -> dict[str, str]:
    """The label ``key`` in both languages, shaped like a bilingual data name."""
    ar, en = LABELS[key]
    return {"ar": ar, "en": en}
