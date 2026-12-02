from placement.applications import submit_application
from placement.notifications import confirmation_message


def apply_and_notify(student, company):
    """Submit an application and return its confirmation, if successful."""
    application = submit_application(student, company)
    message = confirmation_message(application)
    return {"application": application, "message": message}
