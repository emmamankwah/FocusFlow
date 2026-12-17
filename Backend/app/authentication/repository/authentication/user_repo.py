import logging
import os
from typing import Callable

import psycopg2
from psycopg2.extras import RealDictCursor

from app.authentication.settings.db import database_connection

PENDING_USER_EXPIRE_MINUTES = max(
    1,
    int(os.getenv("PENDING_USER_EXPIRE_MINUTES", "30")),
)

_ACTIVE_PENDING_FILTER = (
    "(created_at >= now() - make_interval(mins => %s) "
    "OR EXISTS ("
    "SELECT 1 FROM otp_table o "
    "WHERE o.email = pending_users.email AND o.expired_at >= now()"
    "))"
)


def _purge_expired_pending_users(cursor) -> None:
    """Release abandoned pending registrations so emails/usernames aren't squatted forever."""
    cursor.execute(
        """
        WITH expired AS (
            DELETE FROM pending_users
            WHERE created_at < now() - make_interval(mins => %s)
              AND NOT EXISTS (
                  SELECT 1 FROM otp_table o
                  WHERE o.email = pending_users.email AND o.expired_at >= now()
              )
            RETURNING email
        )
        DELETE FROM otp_table WHERE email IN (SELECT email FROM expired)
        """,
        (PENDING_USER_EXPIRE_MINUTES,),
    )


def _purge_expired_email_changes(cursor) -> None:
    """Release expired pending email changes so abandoned requests don't lock emails."""
    cursor.execute(
        "DELETE FROM pending_email_changes WHERE expires_at < now()"
    )



def _connect():
    connection = database_connection()
    if connection is None:
        raise ConnectionError("Database connection failed.")
    return connection


def get_user_by_email(email:str) -> dict |None:
    connection = _connect()
    try:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                "SELECT u.id, u.first_name, u.last_name, u.email, u.username, u.user_type, "
                "u.password, COALESCE(v.version, 0) AS token_version "
                "FROM users u "
                "LEFT JOIN user_token_versions v ON v.user_id = u.id "
                "WHERE u.email = %s",
                (email,),
            )
            return cursor.fetchone()
    finally:
        connection.close()


def _admin_emails() -> set[str]:
    raw = os.getenv("ADMIN_EMAILS", "")
    return {
        item.strip().lower()
        for item in raw.split(",")
        if item.strip()
    }


def resolve_effective_role(user_row: dict | None) -> str:
    if not user_row:
        return "user"
    if (user_row.get("role") or "").strip().lower() == "admin":
        return "admin"
    email = (user_row.get("email") or "").strip().lower()
    if email and email in _admin_emails():
        return "admin"
    return "user"


def is_user_admin(user_id: int) -> bool:
    connection = _connect()
    try:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                "SELECT email, COALESCE(role, 'user') AS role FROM users WHERE id = %s",
                (user_id,),
            )
            row = cursor.fetchone()
            return resolve_effective_role(dict(row) if row else None) == "admin"
    finally:
        connection.close()


def set_user_role(user_id: int, role: str) -> dict | None:
    if role not in {"user", "admin"}:
        raise ValueError("Invalid role.")
    connection = _connect()
    try:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                "SELECT id, first_name, last_name, username, email, user_type, "
                "COALESCE(role, 'user') AS role "
                "FROM users WHERE id = %s FOR UPDATE",
                (user_id,),
            )
            existing = cursor.fetchone()
            if existing is None:
                connection.rollback()
                return None

            email_norm = (existing.get("email") or "").strip().lower()
            if role == "user" and email_norm in _admin_emails():
                raise ValueError(
                    "Cannot demote an admin user whose email is configured in ADMIN_EMAILS."
                )

            cursor.execute(
                "UPDATE users SET role = %s WHERE id = %s "
                "RETURNING id, first_name, last_name, username, email, user_type, role",
                (role, user_id),
            )
            row = cursor.fetchone()

            if role == "user" and (existing.get("role") or "user").strip().lower() != "user":
                _revoke_auth_sessions_for_user(cursor, user_id)
                _bump_token_version(cursor, user_id)
        connection.commit()
        return dict(row) if row else None
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def get_user_by_id(user_id: int) -> dict | None:
    connection = _connect()
    try:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                "SELECT u.id, u.first_name, u.last_name, u.email, u.username, u.user_type, "
                "COALESCE(u.role, 'user') AS role, "
                "u.password, COALESCE(v.version, 0) AS token_version "
                "FROM users u "
                "LEFT JOIN user_token_versions v ON v.user_id = u.id "
                "WHERE u.id = %s",
                (user_id,),
            )
            return cursor.fetchone()
    finally:
        connection.close()


def get_user_by_username(username: str) -> dict | None:
    connection = _connect()
    try:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                "SELECT id, email, username, password FROM users WHERE username = %s",
                (username,),
            )
            return cursor.fetchone()
    finally:
        connection.close()


def create_user(first_name, last_name, email, username, hash_password, user_type="other"):
    connection = _connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO users (first_name, last_name, email, username, password, user_type) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                (first_name, last_name, email, username, hash_password, user_type),
            )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()




def save_pending_user(first_name, last_name, email, username, hash_password, user_type):
    connection = _connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT pg_advisory_xact_lock(hashtext(LOWER(%s)))",
                (email,),
            )
            _purge_expired_pending_users(cursor)
            _purge_expired_email_changes(cursor)
            if _email_conflict_exists(cursor, email):
                raise ValueError("Email already in use.")
            # One pending row per email; the service refuses re-staging while an
            # active pending row exists, so this is a plain insert.
            cursor.execute(
                """
                INSERT INTO pending_users (first_name, last_name, email, username, password, user_type)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (first_name, last_name, email, username, hash_password, user_type),
            )
        connection.commit()
    except psycopg2.errors.UniqueViolation as exc:
        connection.rollback()
        # Two registrations can pass the pre-checks concurrently; the table's
        # UNIQUE constraint is the final arbiter.
        if exc.diag.constraint_name == "pending_users_username_key":
            raise ValueError("Username already taken.") from exc
        if exc.diag.constraint_name == "pending_users_email_key":
            raise ValueError("Email already in use.") from exc
        raise
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def get_pending_user(email: str) -> dict | None:
    connection = _connect()
    try:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                f"SELECT email FROM pending_users "
                f"WHERE email = %s AND {_ACTIVE_PENDING_FILTER}",
                (email, PENDING_USER_EXPIRE_MINUTES),
            )
            return cursor.fetchone()
    finally:
        connection.close()


def move_pending_user_to_users(email: str) -> None:
    connection = _connect()
    try:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                "SELECT pg_advisory_xact_lock(hashtext(LOWER(%s)))",
                (email,),
            )
            cursor.execute(
                "SELECT first_name, last_name, email, username, password, user_type "
                "FROM pending_users WHERE email = %s FOR UPDATE",
                (email,),
            )
            pending_user = cursor.fetchone()
            if not pending_user:
                raise ValueError("No pending user found for this email.")
            cursor.execute(
                "SELECT 1 FROM users WHERE LOWER(email) = LOWER(%s) LIMIT 1",
                (pending_user["email"],),
            )
            if cursor.fetchone() is not None:
                raise ValueError("Email already in use. Please register again.")
            cursor.execute(
                "INSERT INTO users (first_name, last_name, email, username, password, user_type) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                (
                    pending_user["first_name"],
                    pending_user["last_name"],
                    pending_user["email"],
                    pending_user["username"],
                    pending_user["password"],
                    pending_user["user_type"],
                ),
            )
            cursor.execute("DELETE FROM pending_users WHERE email = %s", (email,))
            cursor.execute("DELETE FROM otp_table WHERE email = %s", (email,))
        connection.commit()
    except psycopg2.errors.UniqueViolation as exc:
        connection.rollback()
        # The username was free at staging time but a verified user claimed it
        # before the code was verified; the pending row can never be promoted.
        if exc.diag.constraint_name == "users_username_key":
            raise ValueError("Username already in use. Please register again.") from exc
        if exc.diag.constraint_name == "users_email_key":
            raise ValueError("Email already in use. Please register again.") from exc
        raise
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def delete_pending_user(email: str) -> None:
    connection = _connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute("DELETE FROM pending_users WHERE email = %s", (email,),)
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def save_otp(email: str, hash_otp: str, created_at, expired_at, total_attempts: int):
    connection = _connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute("DELETE FROM otp_table WHERE email = %s", (email,),)
            cursor.execute(
                """
                INSERT INTO otp_table (email, hash_otp, created_at, expired_at, attempts, total_attempts)
                VALUES (%s, %s, %s, %s, 0, %s)
                """,
                (email, hash_otp, created_at, expired_at, total_attempts),
            )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def get_user_otp(email: str) -> dict | None:
    connection = _connect()
    try:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                "SELECT email, hash_otp, created_at, expired_at, attempts, total_attempts FROM otp_table WHERE email = %s",
                (email,),
            )
            return cursor.fetchone()
    finally:
        connection.close()




def increment_attempts(email: str):
    connection = _connect()
    try:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                "UPDATE otp_table SET attempts = attempts + 1 "
                "WHERE email = %s AND attempts < total_attempts "
                "RETURNING attempts, total_attempts",
                (email,),
            )
            row = cursor.fetchone()
        connection.commit()
        return row
    except Exception:
        connection.rollback()
        logging.exception("Failed to increment OTP attempts")
        raise
    finally:
        connection.close()


def clear_otp(email: str) -> None:
    connection = _connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute("DELETE FROM otp_table WHERE email = %s", (email,),)
        connection.commit()
    except Exception:
        connection.rollback()
        logging.exception("Failed to clear OTP")
        raise
    finally:
        connection.close()


def _verify_otp_table_row(
    cursor,
    email: str,
    verify_fn: Callable[[str], bool],
) -> dict:
    """Lock the OTP row, validate expiry and attempt budget, and increment on mismatch."""
    cursor.execute(
        "SELECT email, hash_otp, created_at, expired_at, attempts, total_attempts, "
        "(expired_at < now()) AS is_expired "
        "FROM otp_table WHERE email = %s FOR UPDATE",
        (email,),
    )
    otp_data = cursor.fetchone()
    if not otp_data or not otp_data["hash_otp"]:
        return {"status": "missing"}

    if otp_data["expired_at"] is None or otp_data["is_expired"]:
        return {"status": "expired"}

    attempts = int(otp_data["attempts"])
    total = int(otp_data["total_attempts"])
    if attempts >= total:
        return {
            "status": "exhausted",
            "attempts": attempts,
            "total_attempts": total,
        }

    if not verify_fn(otp_data["hash_otp"]):
        cursor.execute(
            "UPDATE otp_table SET attempts = attempts + 1 "
            "WHERE email = %s AND attempts < total_attempts "
            "RETURNING attempts, total_attempts",
            (email,),
        )
        updated = cursor.fetchone()
        return {
            "status": "invalid",
            "attempts": int(updated["attempts"]) if updated else attempts + 1,
            "total_attempts": int(updated["total_attempts"]) if updated else total,
        }

    return {"status": "ok"}


def verify_otp_attempt(
    email: str,
    verify_fn: Callable[[str], bool],
) -> dict:
    """Atomically verify an OTP attempt under FOR UPDATE row lock."""
    connection = _connect()
    try:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            result = _verify_otp_table_row(cursor, email, verify_fn)
        connection.commit()
        return result
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def reset_password_with_otp(
    email: str,
    verify_fn: Callable[[str], bool],
    hash_password_fn: Callable[[], str],
) -> dict:
    """Atomically verify a reset OTP under lock, consume it, and update the password."""
    connection = _connect()
    try:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                "SELECT id FROM users WHERE email = %s FOR UPDATE",
                (email,),
            )
            user_row = cursor.fetchone()
            if user_row is None:
                connection.rollback()
                return {"status": "user_missing"}

            result = _verify_otp_table_row(cursor, email, verify_fn)
            if result["status"] != "ok":
                connection.commit()
                return result

            user_id = int(user_row["id"])
            cursor.execute(
                "UPDATE users SET password = %s WHERE id = %s",
                (hash_password_fn(), user_id),
            )
            cursor.execute("DELETE FROM otp_table WHERE email = %s", (email,))
            _revoke_auth_sessions_for_user(cursor, user_id)
            token_version = _bump_token_version(cursor, user_id)
        connection.commit()
        return {"status": "ok", "token_version": token_version}
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def update_user_password(email: str, hashed_password: str) -> int | None:
    connection = _connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT id FROM users WHERE email = %s FOR UPDATE",
                (email,),
            )
            row = cursor.fetchone()
            if row is None:
                connection.rollback()
                return None
            user_id = row["id"]
            cursor.execute(
                "UPDATE users SET password = %s WHERE id = %s",
                (hashed_password, user_id),
            )
            cursor.execute("DELETE FROM otp_table WHERE email = %s", (email,))
            _revoke_auth_sessions_for_user(cursor, user_id)
            token_version = _bump_token_version(cursor, user_id)
        connection.commit()
        return token_version
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def update_user_password_by_id(user_id: int, hashed_password: str) -> int | None:
    connection = _connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE users SET password = %s WHERE id = %s RETURNING id",
                (hashed_password, user_id),
            )
            row = cursor.fetchone()
            if row is None:
                connection.rollback()
                return None
            _revoke_auth_sessions_for_user(cursor, user_id)
            token_version = _bump_token_version(cursor, user_id)
        connection.commit()
        return token_version
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def update_user_profile(user_id: int, first_name, last_name, username):
    connection = _connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE users SET first_name = %s, last_name = %s, "
                "username = %s WHERE id = %s",
                (first_name, last_name, username, user_id),
            )
        connection.commit()
    except psycopg2.errors.UniqueViolation as exc:
        connection.rollback()
        if exc.diag.constraint_name == "users_username_key":
            raise ValueError("Username already taken.") from exc
        raise
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def get_token_version(user_id: int) -> int | None:
    connection = _connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT COALESCE(v.version, 0) AS version "
                "FROM users u "
                "LEFT JOIN user_token_versions v ON v.user_id = u.id "
                "WHERE u.id = %s",
                (user_id,),
            )
            row = cursor.fetchone()
            return row["version"] if row else None
    finally:
        connection.close()


def _bump_token_version(cursor, user_id: int) -> int:
    cursor.execute(
        "INSERT INTO user_token_versions (user_id, version) VALUES (%s, 1) "
        "ON CONFLICT (user_id) DO UPDATE SET "
        "version = user_token_versions.version + 1 "
        "RETURNING version",
        (user_id,),
    )
    return cursor.fetchone()["version"]


def _revoke_auth_sessions_for_user(cursor, user_id: int) -> None:
    cursor.execute(
        "UPDATE auth_sessions SET revoked_at = now() "
        "WHERE user_id = %s AND revoked_at IS NULL",
        (user_id,),
    )


def revoke_user_sessions(user_id: int) -> int | None:
    """Invalidate every access token and refresh session issued to ``user_id``."""
    connection = _connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1 FROM users WHERE id = %s", (user_id,))
            if cursor.fetchone() is None:
                connection.rollback()
                return None
            _revoke_auth_sessions_for_user(cursor, user_id)
            token_version = _bump_token_version(cursor, user_id)
        connection.commit()
        return token_version
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def create_auth_session(
    user_id: int,
    family_id: str,
    token_hash: str,
    expires_at,
    *,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> int:
    """Persist a hashed refresh-token session record."""
    connection = _connect()
    try:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                "DELETE FROM auth_sessions "
                "WHERE user_id = %s AND (expires_at < now() - interval '7 days')",
                (user_id,),
            )
            cursor.execute(
                """
                INSERT INTO auth_sessions
                    (user_id, family_id, token_hash, expires_at, ip_address, user_agent)
                VALUES (%s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (
                    user_id,
                    family_id,
                    token_hash,
                    expires_at,
                    (ip_address or "")[:64] or None,
                    (user_agent or "")[:255] or None,
                ),
            )
            row = cursor.fetchone()
        connection.commit()
        return int(row["id"])
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def get_active_session_user_id(token_hash: str) -> int | None:
    """Return user_id if ``token_hash`` matches an active, unexpired session."""
    connection = _connect()
    try:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                "SELECT user_id FROM auth_sessions "
                "WHERE token_hash = %s AND revoked_at IS NULL AND expires_at > now()",
                (token_hash,),
            )
            row = cursor.fetchone()
            return int(row["user_id"]) if row else None
    finally:
        connection.close()


def rotate_auth_session(
    old_token_hash: str,
    new_token_hash: str,
    new_expires_at,
    *,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> dict:
    """Atomically rotate a refresh session; revoke entire family on token reuse."""
    connection = _connect()
    try:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                "SELECT id, user_id, family_id, expires_at, revoked_at "
                "FROM auth_sessions WHERE token_hash = %s FOR UPDATE",
                (old_token_hash,),
            )
            session = cursor.fetchone()
            if session is None:
                connection.rollback()
                return {"status": "invalid"}

            user_id = int(session["user_id"])
            family_id = session["family_id"]

            if session["revoked_at"] is not None:
                # Reuse of a rotated/revoked refresh token indicates potential theft:
                # revoke the entire token family and invalidate active access tokens.
                cursor.execute(
                    "UPDATE auth_sessions SET revoked_at = now() "
                    "WHERE family_id = %s AND revoked_at IS NULL",
                    (family_id,),
                )
                _bump_token_version(cursor, user_id)
                connection.commit()
                return {"status": "reused", "user_id": user_id}

            cursor.execute(
                "SELECT (expires_at <= now()) AS is_expired FROM auth_sessions WHERE id = %s",
                (session["id"],),
            )
            exp_row = cursor.fetchone()
            if exp_row and exp_row["is_expired"]:
                cursor.execute(
                    "UPDATE auth_sessions SET revoked_at = now() WHERE id = %s",
                    (session["id"],),
                )
                connection.commit()
                return {"status": "expired"}

            cursor.execute(
                "SELECT u.id, COALESCE(v.version, 0) AS token_version "
                "FROM users u "
                "LEFT JOIN user_token_versions v ON v.user_id = u.id "
                "WHERE u.id = %s",
                (user_id,),
            )
            user_row = cursor.fetchone()
            if user_row is None:
                connection.rollback()
                return {"status": "invalid"}

            cursor.execute(
                """
                INSERT INTO auth_sessions
                    (user_id, family_id, token_hash, expires_at, ip_address, user_agent)
                VALUES (%s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (
                    user_id,
                    family_id,
                    new_token_hash,
                    new_expires_at,
                    (ip_address or "")[:64] or None,
                    (user_agent or "")[:255] or None,
                ),
            )
            new_row = cursor.fetchone()
            new_id = int(new_row["id"])

            cursor.execute(
                "UPDATE auth_sessions "
                "SET revoked_at = now(), last_used_at = now(), replaced_by_id = %s "
                "WHERE id = %s",
                (new_id, session["id"]),
            )
        connection.commit()
        return {
            "status": "ok",
            "user_id": user_id,
            "token_version": int(user_row["token_version"]),
            "family_id": family_id,
        }
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def get_pending_email_change(user_id: int) -> dict | None:
    connection = _connect()
    try:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                "SELECT user_id, new_email, otp_hash, attempts, total_attempts, "
                "created_at, expires_at FROM pending_email_changes "
                "WHERE user_id = %s",
                (user_id,),
            )
            return cursor.fetchone()
    finally:
        connection.close()


def save_pending_email_change(
    user_id: int,
    new_email: str,
    otp_hash: str,
    expires_at,
    total_attempts: int,
) -> None:
    connection = _connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1 FROM users WHERE id = %s FOR UPDATE", (user_id,))
            if cursor.fetchone() is None:
                raise ValueError("User not found.")
            cursor.execute(
                "SELECT pg_advisory_xact_lock(hashtext(LOWER(%s)))",
                (new_email,),
            )
            _purge_expired_pending_users(cursor)
            _purge_expired_email_changes(cursor)
            if _email_conflict_exists(cursor, new_email, exclude_user_id=user_id):
                raise ValueError("Email already in use.")
            cursor.execute(
                """
                INSERT INTO pending_email_changes
                    (user_id, new_email, otp_hash, attempts, total_attempts,
                     created_at, expires_at)
                VALUES (%s, %s, %s, 0, %s, now(), %s)
                ON CONFLICT (user_id) DO UPDATE SET
                    new_email = EXCLUDED.new_email,
                    otp_hash = EXCLUDED.otp_hash,
                    attempts = 0,
                    total_attempts = EXCLUDED.total_attempts,
                    created_at = now(),
                    expires_at = EXCLUDED.expires_at
                """,
                (user_id, new_email, otp_hash, total_attempts, expires_at),
            )
        connection.commit()
    except psycopg2.errors.UniqueViolation as exc:
        connection.rollback()
        raise ValueError("Email already in use.") from exc
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def increment_email_change_attempts(user_id: int) -> dict | None:
    connection = _connect()
    try:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                "UPDATE pending_email_changes "
                "SET attempts = attempts + 1 "
                "WHERE user_id = %s AND attempts < total_attempts "
                "RETURNING attempts, total_attempts",
                (user_id,),
            )
            row = cursor.fetchone()
        connection.commit()
        return row
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def delete_pending_email_change(user_id: int) -> None:
    connection = _connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "DELETE FROM pending_email_changes WHERE user_id = %s",
                (user_id,),
            )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def _email_conflict_exists(
    cursor,
    email: str,
    exclude_user_id: int | None = None,
) -> bool:
    exclude = exclude_user_id if exclude_user_id is not None else -1
    cursor.execute(
        f"""
        SELECT 1 FROM users
            WHERE LOWER(email) = LOWER(%s) AND id <> %s
        UNION ALL
        SELECT 1 FROM pending_users
            WHERE LOWER(email) = LOWER(%s) AND {_ACTIVE_PENDING_FILTER}
        UNION ALL
        SELECT 1 FROM pending_email_changes
            WHERE LOWER(new_email) = LOWER(%s) AND user_id <> %s AND expires_at >= now()
        LIMIT 1
        """,
        (
            email,
            exclude,
            email,
            PENDING_USER_EXPIRE_MINUTES,
            email,
            exclude,
        ),
    )
    return cursor.fetchone() is not None


def email_in_use_exact(email: str, exclude_user_id: int | None = None) -> bool:
    connection = _connect()
    try:
        with connection.cursor() as cursor:
            return _email_conflict_exists(cursor, email, exclude_user_id)
    finally:
        connection.close()


def username_in_use(username: str, exclude_user_id: int | None = None) -> bool:
    """True when a verified user or an active pending registration holds the name."""
    exclude_user_id = exclude_user_id if exclude_user_id is not None else -1
    connection = _connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                f"""
                SELECT 1 FROM users
                    WHERE username = %s AND id <> %s
                UNION ALL
                SELECT 1 FROM pending_users
                    WHERE username = %s AND {_ACTIVE_PENDING_FILTER}
                LIMIT 1
                """,
                (username, exclude_user_id, username, PENDING_USER_EXPIRE_MINUTES),
            )
            return cursor.fetchone() is not None
    finally:
        connection.close()


def _complete_email_change_in_cursor(
    cursor,
    user_id: int,
    old_email: str,
    new_email: str,
) -> int:
    _purge_expired_pending_users(cursor)
    _purge_expired_email_changes(cursor)
    cursor.execute(
        "SELECT pg_advisory_xact_lock(hashtext(LOWER(%s)))",
        (new_email,),
    )
    if _email_conflict_exists(cursor, new_email, exclude_user_id=user_id):
        raise ValueError("Email already in use.")

    cursor.execute(
        "UPDATE users SET email = %s WHERE id = %s",
        (new_email, user_id),
    )
    cursor.execute(
        "DELETE FROM pending_email_changes WHERE user_id = %s",
        (user_id,),
    )
    cursor.execute(
        "DELETE FROM otp_table WHERE email IN (%s, %s)",
        (old_email, new_email),
    )
    _revoke_auth_sessions_for_user(cursor, user_id)
    token_version = _bump_token_version(cursor, user_id)
    return token_version


def verify_email_change_attempt(
    user_id: int,
    verify_fn: Callable[[str], bool],
    rate_limit_check_fn: Callable[[str], float] | None = None,
) -> dict:
    """Atomically lock and verify a pending email change OTP, applying the update on success."""
    connection = _connect()
    try:
        checked_email: str | None = None
        if rate_limit_check_fn is not None:
            with connection.cursor(cursor_factory=RealDictCursor) as cursor:
                cursor.execute(
                    "SELECT new_email FROM pending_email_changes WHERE user_id = %s",
                    (user_id,),
                )
                preview = cursor.fetchone()
            connection.rollback()
            if not preview:
                return {"status": "missing"}
            checked_email = preview["new_email"]
            wait = float(rate_limit_check_fn(checked_email) or 0)
            if wait:
                return {"status": "rate_limited", "wait": wait}

        for _ in range(3):
            with connection.cursor(cursor_factory=RealDictCursor) as cursor:
                cursor.execute(
                    "SELECT email FROM users WHERE id = %s FOR UPDATE",
                    (user_id,),
                )
                user_row = cursor.fetchone()
                if user_row is None:
                    cursor.execute(
                        "DELETE FROM pending_email_changes WHERE user_id = %s",
                        (user_id,),
                    )
                    connection.commit()
                    return {"status": "user_missing"}
                old_email = user_row["email"]

                cursor.execute(
                    "SELECT user_id, new_email, otp_hash, attempts, total_attempts, "
                    "expires_at, (expires_at < now()) AS is_expired "
                    "FROM pending_email_changes WHERE user_id = %s FOR UPDATE",
                    (user_id,),
                )
                pending = cursor.fetchone()
                if not pending:
                    connection.commit()
                    return {"status": "missing"}

                new_email = pending["new_email"]
                if rate_limit_check_fn is not None and new_email != checked_email:
                    # Target email changed concurrently; release locks before Redis I/O.
                    connection.rollback()
                    checked_email = new_email
                    wait = float(rate_limit_check_fn(checked_email) or 0)
                    if wait:
                        return {"status": "rate_limited", "wait": wait}
                    continue

                if pending["expires_at"] is None or pending["is_expired"]:
                    cursor.execute(
                        "DELETE FROM pending_email_changes WHERE user_id = %s",
                        (user_id,),
                    )
                    connection.commit()
                    return {"status": "expired"}

                attempts = int(pending["attempts"])
                total = int(pending["total_attempts"])
                if attempts >= total:
                    connection.commit()
                    return {
                        "status": "exhausted",
                        "attempts": attempts,
                        "total_attempts": total,
                    }

                if not verify_fn(pending["otp_hash"]):
                    cursor.execute(
                        "UPDATE pending_email_changes "
                        "SET attempts = attempts + 1 "
                        "WHERE user_id = %s AND attempts < total_attempts "
                        "RETURNING attempts, total_attempts",
                        (user_id,),
                    )
                    updated = cursor.fetchone()
                    connection.commit()
                    return {
                        "status": "invalid",
                        "new_email": new_email,
                        "attempts": int(updated["attempts"]) if updated else attempts + 1,
                        "total_attempts": int(updated["total_attempts"]) if updated else total,
                    }

                try:
                    token_version = _complete_email_change_in_cursor(
                        cursor,
                        user_id,
                        old_email,
                        new_email,
                    )
                except (ValueError, psycopg2.errors.UniqueViolation):
                    cursor.execute(
                        "DELETE FROM pending_email_changes WHERE user_id = %s",
                        (user_id,),
                    )
                    connection.commit()
                    return {"status": "conflict"}

            connection.commit()
            return {
                "status": "ok",
                "old_email": old_email,
                "new_email": new_email,
                "token_version": token_version,
            }

        connection.rollback()
        return {"status": "conflict"}
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def update_user_email_and_bump_version(user_id: int, new_email: str) -> int:
    connection = _connect()
    try:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                "SELECT email FROM users WHERE id = %s FOR UPDATE",
                (user_id,),
            )
            row = cursor.fetchone()
            if row is None:
                raise ValueError("User not found.")
            old_email = row["email"]

            cursor.execute(
                "SELECT user_id FROM pending_email_changes "
                "WHERE user_id = %s AND new_email = %s AND expires_at >= now() FOR UPDATE",
                (user_id, new_email),
            )
            if cursor.fetchone() is None:
                raise ValueError("No active email change. Request a new one.")

            token_version = _complete_email_change_in_cursor(
                cursor,
                user_id,
                old_email,
                new_email,
            )
        connection.commit()
        return token_version
    except psycopg2.errors.UniqueViolation as exc:
        connection.rollback()
        raise ValueError("Email already in use.") from exc
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()
