"""Framework-independent reference rules; not yet wired to an authenticated API."""
from dataclasses import dataclass
from enum import StrEnum
from typing import Mapping

class Kind(StrEnum):
    CDS='CDS'; DS='DS'; UPHC='UPHC'; RPHC='RPHC'; HWC='HWC'

@dataclass(frozen=True)
class Location:
    id: str
    kind: Kind
    parent: str | None = None
    active: bool = True

ALLOWED = {Kind.CDS:{Kind.DS}, Kind.DS:{Kind.UPHC,Kind.RPHC}, Kind.UPHC:{Kind.HWC}, Kind.RPHC:{Kind.HWC}, Kind.HWC:set()}

def validate_tree(nodes: Mapping[str, Location]) -> None:
    if sum(n.kind == Kind.CDS and n.parent is None for n in nodes.values()) != 1:
        raise ValueError('Exactly one CDS root required')
    for key,n in nodes.items():
        if key != n.id or n.kind not in ALLOWED:
            raise ValueError('Invalid node')
        if n.parent is None:
            if n.kind != Kind.CDS: raise ValueError('Invalid root')
        elif n.parent not in nodes or n.kind not in ALLOWED[nodes[n.parent].kind]:
            raise ValueError('Invalid parent or hierarchy edge')
        seen=set(); current=n
        while current.parent is not None:
            if current.id in seen: raise ValueError('Hierarchy cycle')
            seen.add(current.id)
            if current.parent not in nodes: raise ValueError('Unknown ancestor')
            current=nodes[current.parent]

def within_scope(nodes: Mapping[str,Location], scope: str, target: str) -> bool:
    if scope not in nodes or target not in nodes: return False
    seen=set(); current=nodes[target]; found=False
    while True:
        if not current.active or current.id in seen: return False
        seen.add(current.id)
        if current.id == scope: found=True
        if current.parent is None: return found and current.kind == Kind.CDS
        parent=nodes.get(current.parent)
        if parent is None or current.kind not in ALLOWED.get(parent.kind,set()): return False
        current=parent

@dataclass(frozen=True)
class Assignment:
    scope: str
    actions: frozenset[str]
    active: bool=True

CLINICAL = {Kind.UPHC,Kind.RPHC,Kind.HWC}
def permits(nodes: Mapping[str, Location], assignment: Assignment, action: str, target: str, *, identity_active: bool) -> bool:
    if not identity_active or not assignment.active or action not in assignment.actions: return False
    if not within_scope(nodes,assignment.scope,target): return False
    if action in {'dispense','inventory.adjust'} and assignment.scope != target: return False
    if action == 'dispense' and nodes[target].kind not in CLINICAL: return False
    return action in {'inventory.view','dispense','inventory.adjust','patient.view'}
