from rest_framework.views import exception_handler


def api_exception_handler(exc, context):
    response = exception_handler(exc, context)
    if response is None:
        return response

    original = response.data
    fields = None
    if isinstance(original, dict):
        detail = original.get("detail")
        if detail is None:
            fields = original
            message = "The request contains invalid data."
        else:
            message = str(detail)
    elif isinstance(original, list):
        message = "The request contains invalid data."
        fields = original
    else:
        message = str(original)

    code = {
        400: "validation_error",
        401: "authentication_required",
        403: "permission_denied",
        404: "not_found",
        405: "method_not_allowed",
        429: "rate_limited",
    }.get(response.status_code, "request_failed")

    response.data = {"error": {"code": code, "detail": message, "fields": fields}}
    return response
