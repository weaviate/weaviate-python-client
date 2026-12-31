from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, Final, List, Literal, Optional

from weaviate.rbac.models import (
    Role,
    UserTypes,
)

USER_TYPE_DB: Final = "db"
USER_TYPE_OIDC: Final = "oidc"
USER_TYPE = Literal["db", "oidc"]


@dataclass
class OwnUser:
    user_id: str
    roles: Dict[str, Role]
    groups: List[str]
    user_expires_at: Optional[datetime] = field(default=None)


@dataclass
class UserBase:
    user_id: str
    role_names: List[str]
    user_type: UserTypes


@dataclass
class UserDB(UserBase):
    user_type: UserTypes
    active: bool  # Administratively enabled; expiration does not change this value.
    created_at: Optional[datetime] = field(default=None)
    last_used_time: Optional[datetime] = field(default=None)
    api_key_first_letters: Optional[str] = field(default=None)
    user_expires_at: Optional[datetime] = field(default=None)
    namespace: Optional[str] = field(default=None)


@dataclass
class UserOIDC(UserBase):
    user_type: UserTypes = UserTypes.OIDC
