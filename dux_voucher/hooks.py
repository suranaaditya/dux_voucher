app_name = "dux_voucher"
app_title = "Dux Voucher"
app_publisher = "Dux Digitech"
app_description = "Simple Tally-style Payment and Receipt Voucher"
app_email = "aditya.surana@thesvsgroup.org"
app_license = "mit"

required_apps = ["erpnext"]

# Custom fields on Payment Entry and Journal Entry
# Synced automatically on every bench migrate
fixtures = [
    {
        "dt": "Custom Field",
        "filters": [
            ["name", "in", [
                "Payment Entry-custom_source_voucher_doctype",
                "Payment Entry-custom_source_voucher",
                "Journal Entry-custom_source_voucher_doctype",
                "Journal Entry-custom_source_voucher",
                "Company-custom_dux_voucher_settings",
                "Company-custom_voucher_print_logo",
                "Company-custom_voucher_footer_note",
            ]]
        ]
    },
]
# Cancel cascade from backend entries to parent voucher;
# posting-date enforcement on the seven controlled doctypes (handler is
# a no-op when Dux Backdating Settings.enabled = 0).
_BACKDATING = "dux_voucher.dux_voucher.api.backdating.enforce"
# Students are a Party Type: a Student on a JE line must belong to the JE's
# company and sit on its student ledger account; Payment Entry never takes
# a Student (receipts / refunds do). See api/student_ledger.py.
_STUDENT_JE = "dux_voucher.dux_voucher.api.student_ledger.validate_journal_entry"
_STUDENT_PE = "dux_voucher.dux_voucher.api.student_ledger.validate_payment_entry"
doc_events = {
    "Payment Entry": {
        "on_cancel": "dux_voucher.dux_voucher.utils.on_payment_entry_cancel",
        "validate":  _STUDENT_PE,
    },
    "Journal Entry": {
        "on_cancel": "dux_voucher.dux_voucher.utils.on_journal_entry_cancel",
        "validate":  [_BACKDATING, _STUDENT_JE],
    },
    "Payment Voucher":     {"validate": _BACKDATING},
    "Receipt Voucher":     {"validate": _BACKDATING},
    "Ex Student Receipt":  {"validate": _BACKDATING},
    "Ex Student Refund":   {"validate": _BACKDATING},
    "Ex Student Journal Voucher": {"validate": _BACKDATING},
    "Student Fee Receipt": {"validate": _BACKDATING},
    "Student Journal Voucher": {"validate": _BACKDATING},
    "Purchase Order":      {"validate": _BACKDATING},
    "Purchase Receipt":    {"validate": _BACKDATING},
    "Purchase Invoice":    {"validate": _BACKDATING},
}

permission_query_conditions = {
    "Inter-Company Transfer": "dux_voucher.dux_voucher.api.ic_transfer_api.get_ict_permission_query"
}

has_permission = {
    "Inter-Company Transfer": "dux_voucher.dux_voucher.api.ic_transfer_api.ict_has_permission"
}

# Monthly aggregate behind the Trial Balance fast path. A wide
# multi-company trial balance cannot be computed synchronously — 69
# companies grouped by account takes ~38s against 5M GL rows — so the
# aggregate is rebuilt nightly and the report states which tier answered.
scheduler_events = {
    "daily": [
        "dux_voucher.dux_voucher.api.tb_aggregate.rebuild_nightly",
        # Ex-Students Receivable vs the students' ledgers; in-app alert to
        # Accounts Managers when a gap appears or changes.
        "dux_voucher.dux_voucher.api.ex_student_recon.daily_check",
    ],
}

# Inject the "Download Formatted TB" button into the standard ERPNext
# Trial Balance query report. The bundle file lives in public/js/ and
# Frappe's asset bundler concatenates+minifies it on `bench build`.
# See dux_voucher/formatted_reports/PLAN.md §4.4 for why we inject via
# `app_include_js` rather than the originally planned Client Script
# DocType (which doesn't accept "Report" view on Frappe 16.12).
app_include_js = ["formatted_tb_button.bundle.js"]

# Apps
# ------------------

# required_apps = []

# Each item in the list will be shown as an app in the apps page
# add_to_apps_screen = [
# 	{
# 		"name": "dux_voucher",
# 		"logo": "/assets/dux_voucher/logo.png",
# 		"title": "Dux Voucher",
# 		"route": "/dux_voucher",
# 		"has_permission": "dux_voucher.api.permission.has_app_permission"
# 	}
# ]

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/dux_voucher/css/dux_voucher.css"
# app_include_js = "/assets/dux_voucher/js/dux_voucher.js"

# include js, css files in header of web template
# web_include_css = "/assets/dux_voucher/css/dux_voucher.css"
# web_include_js = "/assets/dux_voucher/js/dux_voucher.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "dux_voucher/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
# Journal Entry: scope the party picker to the JE's company when the
# party type is Student (ERPNext sets no query on that field).
doctype_js = {
    "Journal Entry": "public/js/journal_entry_student.js",
    # Purchase Order: "Set Project" on a submitted PO and everything made
    # from it (api/project_tagging.py). The same file serves the list view.
    "Purchase Order": "public/js/purchase_order_project.js",
}
doctype_list_js = {"Purchase Order": "public/js/purchase_order_project.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "dux_voucher/public/icons.svg"

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
# 	"Role": "home_page"
# }

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# automatically load and sync documents of this doctype from downstream apps
# importable_doctypes = [doctype_1]

# Jinja
# ----------

# add methods and filters to jinja environment
# jinja = {
# 	"methods": "dux_voucher.utils.jinja_methods",
# 	"filters": "dux_voucher.utils.jinja_filters"
# }

# Installation
# ------------

# before_install = "dux_voucher.install.before_install"
# after_install = "dux_voucher.install.after_install"

# Uninstallation
# ------------

# before_uninstall = "dux_voucher.uninstall.before_uninstall"
# after_uninstall = "dux_voucher.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "dux_voucher.utils.before_app_install"
# after_app_install = "dux_voucher.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "dux_voucher.utils.before_app_uninstall"
# after_app_uninstall = "dux_voucher.utils.after_app_uninstall"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "dux_voucher.notifications.get_notification_config"

# Permissions
# -----------
# Permissions evaluated in scripted ways

# permission_query_conditions = {
# 	"Event": "frappe.desk.doctype.event.event.get_permission_query_conditions",
# }
#
# has_permission = {
# 	"Event": "frappe.desk.doctype.event.event.has_permission",
# }

# Document Events
# ---------------
# Hook on document methods and events

# doc_events = {
# 	"*": {
# 		"on_update": "method",
# 		"on_cancel": "method",
# 		"on_trash": "method"
# 	}
# }

# Scheduled Tasks
# ---------------

# scheduler_events = {
# 	"all": [
# 		"dux_voucher.tasks.all"
# 	],
# 	"daily": [
# 		"dux_voucher.tasks.daily"
# 	],
# 	"hourly": [
# 		"dux_voucher.tasks.hourly"
# 	],
# 	"weekly": [
# 		"dux_voucher.tasks.weekly"
# 	],
# 	"monthly": [
# 		"dux_voucher.tasks.monthly"
# 	],
# }

# Testing
# -------

# before_tests = "dux_voucher.install.before_tests"

# Extend DocType Class
# ------------------------------
#
# Specify custom mixins to extend the standard doctype controller.
# extend_doctype_class = {
# 	"Task": "dux_voucher.custom.task.CustomTaskMixin"
# }

# Overriding Methods
# ------------------------------
#
# override_whitelisted_methods = {
# 	"frappe.desk.doctype.event.event.get_events": "dux_voucher.event.get_events"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "dux_voucher.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
# before_request = ["dux_voucher.utils.before_request"]
# after_request = ["dux_voucher.utils.after_request"]

# Job Events
# ----------
# before_job = ["dux_voucher.utils.before_job"]
# after_job = ["dux_voucher.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

# auth_hooks = [
# 	"dux_voucher.auth.validate"
# ]

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }

# Translation
# ------------
# List of apps whose translatable strings should be excluded from this app's translations.
# ignore_translatable_strings_from = []

