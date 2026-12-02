def confirmation_message(application):
    """Create a confirmation message for submitted applications."""
    if application["status"] != "submitted":
        return None

    return f"Application submitted for student {application['student_id']}."
