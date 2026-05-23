from __future__ import annotations

import ast
import inspect
import textwrap
import warnings
from collections.abc import Callable, Mapping
from typing import Any

from skaal.inference.model import BlueprintResource, ResourceKind
from skaal.permissions.method_table import METHOD_TABLES, UNKNOWN_METHOD_FALLBACK
from skaal.permissions.verbs import Permission, PermissionSet, PermissionVerb

_COMPUTE_KINDS: frozenset[ResourceKind] = frozenset(
    {
        ResourceKind.FUNCTION,
        ResourceKind.ASGI_SERVICE,
        ResourceKind.SCHEDULE,
        ResourceKind.JOB,
    }
)

_RELATIONAL_SESSION_METHODS: dict[str, PermissionVerb] = {
    "add": PermissionVerb.WRITE,
    "delete": PermissionVerb.WRITE,
    "exec": PermissionVerb.READ,
    "get": PermissionVerb.READ,
}


def infer_permissions(
    fn: Callable[..., Any], *, max_helper_depth: int = 2, warn: bool = True
) -> PermissionSet:
    """Infer resource permissions from one compute function's source."""
    visitor = _PermissionVisitor(fn, max_helper_depth=max_helper_depth, warn=warn)
    return visitor.run()


class _PermissionVisitor(ast.NodeVisitor):
    def __init__(self, fn: Callable[..., Any], *, max_helper_depth: int, warn: bool) -> None:
        self._root = inspect.unwrap(fn)
        self._globals: dict[str, object] = _namespace_for(self._root)
        self._seen_helpers: set[object] = set()
        self._max_helper_depth = max_helper_depth
        self._warn_enabled = warn
        self._permissions: list[Permission] = []
        self._resource_names = _resource_names(self._globals)
        self._compute_names = _compute_names(self._globals)
        self._session_resources: dict[str, BlueprintResource] = {}
        self._module_name = getattr(self._root, "__module__", None)
        self._walk_callable(self._root, depth=0)

    def run(self) -> PermissionSet:
        return PermissionSet(permissions=tuple(self._permissions))

    def visit_Assign(self, node: ast.Assign) -> None:
        if len(node.targets) != 1:
            self.generic_visit(node)
            return
        target = node.targets[0]
        if not isinstance(target, ast.Name):
            self.generic_visit(node)
            return
        if isinstance(node.value, ast.Name):
            resource = self._resource_names.get(node.value.id)
            if resource is not None:
                self._resource_names[target.id] = resource
            compute = self._compute_names.get(node.value.id)
            if compute is not None:
                self._compute_names[target.id] = compute
            session_resource = self._session_resources.get(node.value.id)
            if session_resource is not None:
                self._session_resources[target.id] = session_resource
        self.generic_visit(node)

    def visit_AsyncWith(self, node: ast.AsyncWith) -> None:
        previous_sessions = dict(self._session_resources)
        for item in node.items:
            if item.optional_vars is None or not isinstance(item.optional_vars, ast.Name):
                continue
            resource = self._session_resource_for(item.context_expr)
            if resource is not None:
                self._session_resources[item.optional_vars.id] = resource
        try:
            self.generic_visit(node)
        finally:
            self._session_resources = previous_sessions

    def visit_Call(self, node: ast.Call) -> None:
        if self._maybe_record_invoke(node):
            self.generic_visit(node)
            return
        if self._maybe_record_resource_call(node):
            self.generic_visit(node)
            return
        self._maybe_recurse_helper(node)
        self.generic_visit(node)

    def _walk_callable(self, fn: Callable[..., Any], *, depth: int) -> None:
        if fn in self._seen_helpers:
            return
        self._seen_helpers.add(fn)
        helper_namespace = _namespace_for(fn)
        previous_resources = self._resource_names
        previous_computes = self._compute_names
        self._resource_names = {**self._resource_names, **_resource_names(helper_namespace)}
        self._compute_names = {**self._compute_names, **_compute_names(helper_namespace)}
        try:
            source = textwrap.dedent(inspect.getsource(fn))
        except (OSError, TypeError):
            self._resource_names = previous_resources
            self._compute_names = previous_computes
            return
        tree = ast.parse(source)
        function_def = next(
            (
                node
                for node in ast.walk(tree)
                if isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef))
                and node.name == fn.__name__
            ),
            None,
        )
        if function_def is None:
            return
        previous_depth = getattr(self, "_depth", 0)
        self._depth = depth
        try:
            self.visit(function_def)
        finally:
            self._depth = previous_depth
            self._resource_names = previous_resources
            self._compute_names = previous_computes

    def _maybe_record_invoke(self, node: ast.Call) -> bool:
        if isinstance(node.func, ast.Name):
            target = self._compute_names.get(node.func.id)
            if target is not None:
                self._permissions.append(Permission(verb=PermissionVerb.INVOKE, target=target.id))
                return True
        if isinstance(node.func, ast.Attribute) and node.func.attr in {"invoke", "invoke_stream"}:
            if not node.args:
                return False
            target = self._resolve_identifier(node.args[0])
            if target is not None and target.kind in _COMPUTE_KINDS:
                self._permissions.append(Permission(verb=PermissionVerb.INVOKE, target=target.id))
                return True
        return False

    def _maybe_record_resource_call(self, node: ast.Call) -> bool:
        if not isinstance(node.func, ast.Attribute):
            return False
        session_resource = self._session_resource_for(node.func.value)
        if session_resource is not None:
            verb = _RELATIONAL_SESSION_METHODS.get(node.func.attr)
            if verb is None:
                return False
            self._permissions.append(Permission(verb=verb, target=session_resource.id))
            return True
        resource = self._resolve_identifier(node.func.value)
        if resource is None or resource.kind not in METHOD_TABLES:
            return False
        if node.func.attr == "native":
            self._warn(
                f"cannot infer permissions for native client calls on {resource.id}; "
                "using coarse fallback permissions"
            )
            self._permissions.extend(
                Permission(verb=verb, target=resource.id) for verb in UNKNOWN_METHOD_FALLBACK
            )
            return True
        verb = METHOD_TABLES[resource.kind].get(node.func.attr)
        if verb is not None:
            self._permissions.append(Permission(verb=verb, target=resource.id))
            return True
        self._warn(
            f"cannot infer permissions for {resource.id}.{node.func.attr}(...) exactly; "
            "using coarse fallback permissions"
        )
        self._permissions.extend(
            Permission(verb=verb, target=resource.id) for verb in UNKNOWN_METHOD_FALLBACK
        )
        return True

    def _maybe_recurse_helper(self, node: ast.Call) -> None:
        if self._depth >= self._max_helper_depth:
            return
        if not isinstance(node.func, ast.Name):
            return
        helper = self._globals.get(node.func.id)
        if not inspect.isfunction(helper):
            return
        if getattr(helper, "__module__", None) != getattr(
            self, "_module", getattr(helper, "__module__", None)
        ):
            return
        if helper in self._compute_names.values() or helper in self._resource_names.values():
            return
        self._walk_callable(helper, depth=self._depth + 1)

    def _resolve_identifier(self, node: ast.AST) -> BlueprintResource | None:
        if isinstance(node, ast.Name):
            return self._resource_names.get(node.id) or self._compute_names.get(node.id)
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            value = self._globals.get(node.value)
            inferred = getattr(value, "__skaal_inferred__", None)
            if isinstance(inferred, BlueprintResource):
                return inferred
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "getattr"
        ):
            self._warn(
                "cannot infer permissions for dynamic getattr dispatch; use explicit overrides"
            )
            return None
        return None

    def _session_resource_for(self, node: ast.AST) -> BlueprintResource | None:
        if isinstance(node, ast.Name):
            resource = self._session_resources.get(node.id)
            if resource is not None:
                return resource
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            return None
        if node.func.attr != "session":
            return None
        resource = self._resolve_identifier(node.func.value)
        if resource is None or resource.kind is not ResourceKind.RELATIONAL:
            return None
        return resource

    def _warn(self, message: str) -> None:
        if not self._warn_enabled:
            return
        warnings.warn(message, stacklevel=3)

    @property
    def _module(self) -> str | None:
        return self._module_name


def _resource_names(namespace: Mapping[str, object]) -> dict[str, BlueprintResource]:
    resolved: dict[str, BlueprintResource] = {}
    for name, value in namespace.items():
        inferred = getattr(value, "__skaal_inferred__", None)
        if isinstance(inferred, BlueprintResource) and inferred.kind not in _COMPUTE_KINDS:
            resolved[name] = inferred
    return resolved


def _compute_names(namespace: Mapping[str, object]) -> dict[str, BlueprintResource]:
    resolved: dict[str, BlueprintResource] = {}
    for name, value in namespace.items():
        inferred = getattr(value, "__skaal_inferred__", None)
        if isinstance(inferred, BlueprintResource) and inferred.kind in _COMPUTE_KINDS:
            resolved[name] = inferred
    return resolved


def _namespace_for(fn: Callable[..., Any]) -> dict[str, object]:
    closure = inspect.getclosurevars(fn)
    namespace: dict[str, object] = {}
    namespace.update(closure.builtins)
    namespace.update(closure.globals)
    namespace.update(closure.nonlocals)
    namespace.update(getattr(fn, "__globals__", {}))
    return namespace


__all__ = ["infer_permissions"]
