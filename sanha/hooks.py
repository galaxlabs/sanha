
app_name = "sanha"
app_title = "Sanha"
app_publisher = "Sanha Halal Pakistan "
app_description = "Sanha"
app_email = "sanha@nomail.com"
app_license = "mit"


#required_apps = []

add_to_apps_screen = [
	{
		"name": "Evaluation App",
		"logo": "/assets/sanha/images/sanha-logo.png",
		"title": "Sanha Evaluation App",
		"route": "app/sanha",
		"has_permission": "sanha.has_app_permission",
	},
]

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
app_include_css = "/assets/sanha/css/sanha.css"
# app_include_js = "/assets/sanha/js/sanha.js"

app_include_js = [
    "/assets/sanha/js/workspace.js",
]

    # JavaScript file for client_dashboard workspace
    # Add similar entries for other workspaces if needed
# include js, css files in header of web template
# web_include_css = "/assets/sanha/css/sanha.css"
# web_include_js = "/assets/sanha/js/sanha.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "sanha/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
# doctype_js = {"doctype" : "public/js/doctype.js"}
# doctype_list_js = {"doctype" : "public/js/doctype_list.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "sanha/public/icons.svg"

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

# Jinja
# ----------

# add methods and filters to jinja environment
# jinja = {
# 	"methods": "sanha.utils.jinja_methods",
# 	"filters": "sanha.utils.jinja_filters"
# }

# Installation
# ------------

# before_install = "sanha.install.before_install"
# after_install = "sanha.install.after_install"

# Uninstallation
# ------------

# before_uninstall = "sanha.uninstall.before_uninstall"
# after_uninstall = "sanha.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "sanha.utils.before_app_install"
# after_app_install = "sanha.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "sanha.utils.before_app_uninstall"
# after_app_uninstall = "sanha.utils.after_app_uninstall"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "sanha.notifications.get_notification_config"

# Permissions
# -----------
# Permissions evaluated in scripted ways

# permission_query_conditions = {
# 	"Event": "frappe.desk.doctype.event.event.get_permission_query_conditions",
# }
# Client records are scoped server-side; staff roles retain full Query access.
permission_query_conditions = {
	"Query": "sanha.sanha.doctype.query.query.get_permission_query_conditions",
	"Learning Playlist": "sanha.sanha.doctype.learning_playlist.learning_playlist.get_permission_query_conditions",
}
#
# has_permission = {
# 	"Event": "frappe.desk.doctype.event.event.has_permission",
# }
has_permission = {
	"Query": "sanha.sanha.doctype.query.query.has_permission",
	"Learning Playlist": "sanha.sanha.doctype.learning_playlist.learning_playlist.has_permission",
}

# DocType Class
# ---------------
# Override standard doctype classes

# override_doctype_class = {
# 	"ToDo": "custom_app.overrides.CustomToDo"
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
# 		"sanha.tasks.all"
# 	],
# 	"daily": [
# 		"sanha.tasks.daily"
# 	],
# 	"hourly": [
# 		"sanha.tasks.hourly"
# 	],
# 	"weekly": [
# 		"sanha.tasks.weekly"
# 	],
# 	"monthly": [
# 		"sanha.tasks.monthly"
# 	],
# }

# Testing
# -------

# before_tests = "sanha.install.before_tests"

# Overriding Methods
# ------------------------------
#
# override_whitelisted_methods = {
# 	"frappe.desk.doctype.event.event.get_events": "sanha.event.get_events"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "sanha.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
# before_request = ["sanha.utils.before_request"]
# after_request = ["sanha.utils.after_request"]

# Job Events
# ----------
# before_job = ["sanha.utils.before_job"]
# after_job = ["sanha.utils.after_job"]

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
# 	"sanha.auth.validate"
# ]

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }

# doc_events = {
#     "Query": {
#         "on_submit": "sanha.sanha.doctype.query.query.send_query_notification",
#         # "on_update": "sanha.sanha.doctype.query.query.send_status_update_notification",
#         # "validate":  "sanha.sanha.doctype.query.query.notify_expiring_documents"
#     }
# }
fixtures = [
    {"doctype": "Workflow"},
    {"doctype": "Workflow State"},
    {"doctype": "Workflow Action Master"},
    {"doctype": "Custom DocPerm", "filters": [["parent", "in", ["File", "Documents"]]]},
    {"doctype": "Property Setter"},
    {"doctype": "Custom Field"},
]



        # add your role profiles here if any
    




# scheduler_events = {
#     "cron": {
#         "*/1 * * * *": [
#             "sanha.sanha.doctype.query.query.flush_email_queue"
#         ]
#     }
# }
# Include API endpoints
doc_events = {
    "Communication": {
        "after_insert": ["sanha.api.mailbox.auto_link", "sanha.api.system_messages.from_communication"]
    },
    "Query": {
        "validate": "sanha.dup_register.validate_query",
        "on_update": ["sanha.api.review_cache.schedule_review", "sanha.api.material_memory.on_query_update", "sanha.api.system_messages.on_query_update"]
    },
    "Comment": {
        "after_insert": "sanha.sanha.doctype.query.query.notify_system_managers_on_client_query_comment"
    }
}
scheduler_events = {
	"cron": {
		"*/1 * * * *": [
			"sanha.tasks.submit_ready_client_drafts"
		]
	},
	"daily": [
		"sanha.api.entity_cleanup.enqueue_daily",
		"sanha.sanha.doctype.client.client.update_all_client_statuses",
		"sanha.dup_register.scan_and_sync",
		"sanha.tasks.refresh_copyright_year",
		"sanha.api.client_reminder.daily",
		"sanha.api.material_memory.daily"
	]
}
on_login = "sanha.api.auth.redirect_client_after_login"
