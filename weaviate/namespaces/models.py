from dataclasses import dataclass, field
from typing import List, Literal, Optional

NamespaceState = Literal["active", "suspended", "resuming", "deleting"]


@dataclass
class Namespace:
    """A namespace as returned by Weaviate.

    Attributes:
        name: The namespace name.
        home_nodes: The cluster nodes that hold the namespace's shards.
        state: The lifecycle state. `resuming` is defined by the server API but no server release sets it.
    """

    name: str
    home_nodes: List[str] = field(default_factory=list)
    state: Optional[NamespaceState] = None
