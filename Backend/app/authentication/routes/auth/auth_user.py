"""Authentication routes and HTTP status mapping for service results."""

import re

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials

from app.authentication.model.user import (
    ChangePassword,
    EmailChangeRequest,
    EmailChangeVerification,
    OtpRequest,
    OtpResend,
    OtpVerification,
    ResetPassword,
    UserLogin,
    UserProfileUpdate,
    UserRegister,
)
from app.authentication.security.current_user import bearer_scheme, get_current_user_id
from app.authentication.security.rate_limit import extract_client_ip
from app.authentication.security.sessions import (
    CSRF_COOKIE_NAME,
    CSRF_HEADER_NAME,
    REFRESH_COOKIE_NAME,
    clear_session_cookies,
    set_session_cookies,
    validate_csrf,
)
from app.authentication.service.auth_service.service_users import (
    cancel_email_change as cancel_email_change_user,
    change_password as change_password_user,
    get_profile as get_profile_user,
    login_user,
    logout_user,
    refresh_user_session,
    register_user,
    request_email_change as request_email_change_user,
    request_otp,
    resend_otp,
    reset_password,
    resolve_user_id_from_refresh_cookie,
    update_profile as update_profile_user,
    verify_email_change as verify_email_change_user,
    verify_otp,
    verify_reset_otp as verify_reset_otp_user,
)

router = APIRouter(prefix="/auth", tags=["auth"])


_RETRY_AFTER_RE = re.compile(r"(\d+)\s+(second|minute)", re.IGNORECASE)
_INTERNAL_KEYS = {"retryAfter", "_refresh_token", "_clear_cookies", "_status"}


def _retry_after_seconds(message: str, result: dict) -> int | None:
    value = result.get("retryAfter")
    if value is not None:
        return int(value)

    match = _RETRY_AFTER_RE.search(message)
    if not match:
        return None
    amount = int(match.group(1))
    return amount * 60 if match.group(2).lower().startswith("minute") else amount


def _auth_response(result: dict):
    """Keep service error bodies stable while returning an appropriate status and cookies."""
    refresh_token = result.get("_refresh_token")
    clear_cookies = bool(result.get("_clear_cookies"))
    explicit_status = result.get("_status")
    error = result.get("error")

    body = {key: value for key, value in result.items() if key not in _INTERNAL_KEYS}

    if not error:
        if refresh_token or clear_cookies or explicit_status:
            response = JSONResponse(status_code=int(explicit_status or 200), content=body)
            if refresh_token:
                csrf = set_session_cookies(response, str(refresh_token))
                response.headers[CSRF_HEADER_NAME] = csrf
            elif clear_cookies:
                clear_session_cookies(response)
            return response
        return body

    message = str(error).lower()
    if explicit_status:
        status_code = int(explicit_status)
    elif "too many" in message:
        status_code = 429
    elif "could not" in message or "unavailable" in message:
        status_code = 503
    elif any(
        term in message
        for term in ("already registered", "already taken", "already in use")
    ):
        status_code = 409
    elif "not found" in message or "no registration" in message:
        status_code = 404
    elif "current password is incorrect" in message:
        # The Bearer token is still valid, so this is authorization, not
        # authentication. A 401 here would make clients discard the session.
        status_code = 403
    elif "invalid email or password" in message or "not authenticated" in message:
        status_code = 401
    else:
        status_code = 400

    headers: dict[str, str] = {}
    if status_code == 429:
        retry_after = _retry_after_seconds(message, result)
        if retry_after is not None:
            headers["Retry-After"] = str(retry_after)

    response = JSONResponse(status_code=status_code, content=body, headers=headers)
    if clear_cookies:
        clear_session_cookies(response)
    return response


def _client_ip(request: Request) -> str:
    peer = request.client.host if request.client else None
    return extract_client_ip(peer, request.headers.get("x-forwarded-for"))


def _user_agent(request: Request) -> str | None:
    return request.headers.get("user-agent")


@router.post("/register")
def register(user_data: UserRegister, request: Request):
    return _auth_response(register_user(user_data, _client_ip(request)))


@router.post("/login")
def login(user: UserLogin, request: Request):
    return _auth_response(
        login_user(user, _client_ip(request), _user_agent(request))
    )


@router.get("/csrf")
def csrf_token(request: Request):
    """Expose the double-submit CSRF cookie value to allowlisted CORS origins."""
    token = (request.cookies.get(CSRF_COOKIE_NAME) or "").strip()
    return {"csrf_token": token}


@router.post("/refresh")
def refresh(request: Request):
    raw_refresh = request.cookies.get(REFRESH_COOKIE_NAME)
    if not raw_refresh:
        return JSONResponse(
            status_code=401,
            content={"error": "Not authenticated."},
        )
    if not validate_csrf(request):
        return JSONResponse(
            status_code=403,
            content={"error": "Invalid CSRF token."},
        )
    return _auth_response(
        refresh_user_session(raw_refresh, _client_ip(request), _user_agent(request))
    )


@router.post("/logout")
def logout(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
):
    user_id: int | None = None
    if credentials is not None:
        try:
            user_id = get_current_user_id(credentials)
        except HTTPException as exc:
            # Expired or invalid Bearer tokens must fall back to the refresh
            # cookie so logout still terminates the server session and cookies.
            if exc.status_code != 401:
                raise

    if user_id is None:
        raw_refresh = request.cookies.get(REFRESH_COOKIE_NAME)
        if not raw_refresh:
            if credentials is not None:
                response = JSONResponse(
                    status_code=401,
                    content={"error": "Not authenticated.", "detail": "Not authenticated."},
                )
                clear_session_cookies(response)
                return response
            raise HTTPException(status_code=401, detail="Not authenticated.")
        if not validate_csrf(request):
            return JSONResponse(
                status_code=403,
                content={"error": "Invalid CSRF token."},
            )
        user_id = resolve_user_id_from_refresh_cookie(raw_refresh)
        if user_id is None:
            response = JSONResponse(
                status_code=401,
                content={"error": "Not authenticated."},
            )
            clear_session_cookies(response)
            return response

    return _auth_response(logout_user(user_id))


@router.post("/verify-otp")
def verify(payload: OtpVerification, request: Request):
    return _auth_response(
        verify_otp(payload.email, payload.otp, _client_ip(request))
    )


@router.post("/verify-reset-otp")
def verify_reset(payload: OtpVerification, request: Request):
    return _auth_response(
        verify_reset_otp_user(payload.email, payload.otp, _client_ip(request))
    )


@router.post("/resend-otp")
def resend(payload: OtpResend, request: Request):
    return _auth_response(resend_otp(payload.email, _client_ip(request)))


@router.post("/forgot-password")
def forgot_password(payload: OtpRequest, request: Request):
    return _auth_response(request_otp(payload.email, _client_ip(request)))


@router.post("/reset-password")
def reset(payload: ResetPassword, request: Request):
    return _auth_response(
        reset_password(
            payload.email,
            payload.otp,
            payload.newPassword,
            _client_ip(request),
        )
    )


@router.get("/profile")
def profile(user_id: int = Depends(get_current_user_id)):
    return _auth_response(get_profile_user(user_id))


@router.put("/profile")
def update_profile(
    payload: UserProfileUpdate,
    user_id: int = Depends(get_current_user_id),
):
    return _auth_response(update_profile_user(user_id, payload))


@router.post("/profile/email")
def request_email_change(
    payload: EmailChangeRequest,
    user_id: int = Depends(get_current_user_id),
):
    return _auth_response(
        request_email_change_user(
            user_id,
            payload.newEmail,
            payload.currentPassword,
        )
    )


@router.post("/profile/email/verify")
def verify_email_change(
    payload: EmailChangeVerification,
    request: Request,
    user_id: int = Depends(get_current_user_id),
):
    return _auth_response(
        verify_email_change_user(
            user_id,
            payload.otp,
            _client_ip(request),
            _user_agent(request),
        )
    )


@router.delete("/profile/email")
def cancel_email_change(
    user_id: int = Depends(get_current_user_id),
):
    return _auth_response(cancel_email_change_user(user_id))


@router.post("/change-password")
def change_password(
    payload: ChangePassword,
    request: Request,
    user_id: int = Depends(get_current_user_id),
):
    return _auth_response(
        change_password_user(
            user_id,
            payload.oldPassword,
            payload.newPassword,
            _client_ip(request),
            _user_agent(request),
        )
    )
