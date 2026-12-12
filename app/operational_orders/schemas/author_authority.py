"""First-block author and supervisor authority transport."""
from datetime import datetime

from pydantic import BaseModel, Field


class AuthorAssignmentSelectIn(BaseModel):
    author_person_id: int = Field(ge=1)
    author_assignment_id: int = Field(ge=1)
    expected_version: int | None = Field(default=None, ge=1)


class AuthorAssignmentConfirmIn(BaseModel):
    basis: str = Field(min_length=1, max_length=2000)
    expected_version: int | None = Field(default=None, ge=1)


class AuthorAssignmentStateOut(BaseModel):
    workspace_id: int
    author_person_id: int | None
    author_assignment_id: int | None
    author_assignment_confirmed_by_user_id: int | None
    author_assignment_confirmed_at: datetime | None
    author_assignment_confirmation_basis: str | None
    version: int


class SupervisorAuthorityConfirmIn(BaseModel):
    supervisor_user_id: int = Field(ge=1)
    basis: str = Field(min_length=1, max_length=2000)
    starts_at: datetime
    ends_at: datetime | None = None


class SupervisorAuthorityOut(BaseModel):
    id: int
    workspace_id: int
    author_assignment_id: int
    supervisor_user_id: int
    org_unit_id: int
    basis: str
    confirmed_by_user_id: int
    granted_by_user_id: int | None
    granted_at: datetime | None
    starts_at: datetime
    ends_at: datetime | None
    revoked_at: datetime | None
    revoked_by_user_id: int | None
