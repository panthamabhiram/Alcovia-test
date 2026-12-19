"""Centralized authentication and authorization rules for all tools."""

from typing import TYPE_CHECKING
from .schemas import ToolError

if TYPE_CHECKING:
    from .store import DataStore

VALID_ROLES = {"teen", "parent", "coach"}


def authenticate_caller(store: "DataStore", caller_id: str, role: str) -> str:
    """Validate role and verify caller_id exists for that role. Returns normalized caller_id."""
    if not isinstance(role, str) or role not in VALID_ROLES:
        raise ToolError("invalid_request", f"Invalid role '{role}'. Must be one of: teen, parent, coach.")
    if not isinstance(caller_id, str) or not caller_id.strip():
        raise ToolError("invalid_request", "caller_id must be a non-empty string.")

    norm_id = caller_id.strip().upper()
    if role == "teen":
        if norm_id not in store.students:
            raise ToolError("forbidden", f"Unknown teen caller '{caller_id}'.")
    elif role == "parent":
        if norm_id not in store.parents:
            raise ToolError("forbidden", f"Unknown parent caller '{caller_id}'.")
    elif role == "coach":
        if norm_id not in store.coaches:
            raise ToolError("forbidden", f"Unknown coach caller '{caller_id}'.")
    return norm_id


def get_authorized_student_ids(store: "DataStore", caller_id: str, role: str) -> set[str]:
    """Return the set of student_ids the authenticated caller is allowed to access."""
    if role == "teen":
        return {caller_id} if caller_id in store.students else set()
    if role == "parent":
        parent = store.parents.get(caller_id)
        if not parent:
            return set()
        return {sid.upper() for sid in parent.get("student_ids", []) if sid.upper() in store.students}
    if role == "coach":
        coach = store.coaches.get(caller_id)
        if not coach:
            return set()
        return {sid.upper() for sid in coach.get("student_ids", []) if sid.upper() in store.students}
    return set()


def authorize_student(store: "DataStore", caller_id: str, role: str, student_id: str) -> str:
    """Ensure student exists and caller is authorized for them. Returns normalized student_id."""
    if not isinstance(student_id, str) or not student_id.strip():
        raise ToolError("invalid_request", "student_id must be a non-empty string.")

    norm_student_id = student_id.strip().upper()
    if norm_student_id not in store.students:
        raise ToolError("not_found", f"Student '{student_id}' not found.")

    allowed = get_authorized_student_ids(store, caller_id, role)
    if norm_student_id not in allowed:
        raise ToolError(
            "forbidden",
            f"Caller '{caller_id}' ({role}) is not authorized to access student '{norm_student_id}'.",
        )
    return norm_student_id
