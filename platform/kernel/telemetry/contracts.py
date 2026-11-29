"""Spans on every public contract function, without editing the contracts. An import hook wraps each
`modules.<m>.contract` the moment its body finishes, before any other module can bind a name from it.
A span carries the module and the operation only: never an argument, a result or an exception text."""
import functools
import importlib.abc
import importlib.machinery
import inspect
import re
import sys
import threading
import time
import typing
import weakref
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from datetime import UTC, datetime
from typing import Any

from opentelemetry import context as otel_context
from opentelemetry import trace
from opentelemetry.trace import Span, SpanKind

from kernel.telemetry import recent
from kernel.telemetry.context import current_request_id
from kernel.telemetry.tracing import _finish_span, bounded_name, get_state, outcome_of, record_measure

CONTRACT_PATTERN = re.compile(r"^modules\.([a-z_][a-z0-9_]*)\.contract$")
_TYPING_MODULES = frozenset({"typing", "typing_extensions"})
_PLAIN_ITERATOR_MODULES = frozenset({"builtins"})


class _Scope:
    """One contract call's span, its outcome and its recording. Finishing is idempotent."""

    def __init__(self, module: str, operation: str) -> None:
        self.module = module
        self.operation = operation
        self.started = time.perf_counter()
        self.span: Span | None = None
        self._lock = threading.Lock()
        self.open = True
        try:
            self.span = get_state().tracer.start_span(
                f"{module}.{operation}", kind=SpanKind.INTERNAL,
                attributes={"afi.module": bounded_name(module), "afi.operation": bounded_name(operation)},
                record_exception=False, set_status_on_exception=False,
            )
        except Exception:
            self.span = None
        self.request_id = _safe(current_request_id)
        self.trace_id = _trace_id(self.span)

    def activate(self) -> AbstractContextManager:
        if self.span is None or not self.open:
            return nullcontext()
        return trace.use_span(self.span, end_on_exit=False, record_exception=False, set_status_on_exception=False)

    def finish(self, exc: BaseException | None) -> None:
        with self._lock:
            if not self.open:
                return
            self.open = False
        outcome = outcome_of(None, exc)
        duration_ms = (time.perf_counter() - self.started) * 1000.0
        try:
            _finish_span(self.span, outcome, exc)
            if self.span is not None:
                self.span.end()
        except Exception:
            pass
        try:
            record_measure("contract", duration_ms, {
                "afi.module": self.module, "afi.operation": self.operation, "afi.outcome": outcome,
            })
        except Exception:
            pass
        try:
            error_type = type(exc).__qualname__ if exc is not None and outcome != "ok" else None
            recent.record_call(recent.ContractCall(
                module=self.module, operation=self.operation, outcome=outcome, error_type=error_type,
                duration_ms=duration_ms, ended_at=datetime.now(UTC), request_id=self.request_id,
                trace_id=self.trace_id,
            ))
        except Exception:
            pass

    def adopt(self, result: Any) -> Any:
        """Keep the span open for a generator or a custom iterator; otherwise finish it. Never raises."""
        try:
            if inspect.isgenerator(result):
                return _traced_generator(result, self)
            kind = type(result)
            if hasattr(kind, "__next__") and kind.__module__ not in _PLAIN_ITERATOR_MODULES:
                return _TracedIterator(result, self)
        except Exception:
            pass
        self.finish(None)
        return result


def _safe(function: Callable[[], Any]) -> Any:
    try:
        return function()
    except Exception:
        return None


def _trace_id(span: Span | None) -> str | None:
    try:
        context = span.get_span_context() if span is not None else None
        return format(context.trace_id, "032x") if context is not None and context.is_valid else None
    except Exception:
        return None


def _traced_generator(inner: typing.Generator, scope: _Scope) -> typing.Generator:
    generator = _generator_steps(inner, scope)
    weakref.finalize(generator, scope.finish, None)  # a generator never started runs no body to finish in
    return generator


def _generator_steps(inner: typing.Generator, scope: _Scope):
    try:
        with scope.activate():
            item = next(inner)
        while True:
            try:
                sent = yield item
            except GeneratorExit:
                with scope.activate():
                    inner.close()
                raise
            except BaseException as thrown:
                with scope.activate():
                    item = inner.throw(thrown)
            else:
                with scope.activate():
                    item = inner.send(sent)
    except StopIteration as stop:
        scope.finish(None)
        return stop.value
    except BaseException as caught:
        scope.finish(caught)
        raise


class _TracedIterator:
    """Proxy of a custom iterator: the span is active only while the inner `__next__` runs."""

    def __init__(self, inner: Any, scope: _Scope) -> None:
        self._afi_inner = inner
        self._afi_scope = scope

    @property
    def __class__(self):  # type: ignore[override]
        return type(self._afi_inner)

    def __getattr__(self, name: str) -> Any:
        if name in ("_afi_inner", "_afi_scope"):
            raise AttributeError(name)
        return getattr(self._afi_inner, name)

    def __iter__(self) -> "_TracedIterator":
        return self

    def __next__(self) -> Any:
        scope = self._afi_scope
        try:
            with scope.activate():
                return next(self._afi_inner)
        except StopIteration:
            scope.finish(None)
            raise
        except BaseException as caught:
            scope.finish(caught)
            raise

    def close(self) -> None:
        scope = self._afi_scope
        try:
            closer = getattr(self._afi_inner, "close", None)
            if closer is not None:
                with scope.activate():
                    closer()
        except BaseException as caught:
            scope.finish(caught)
            raise
        scope.finish(None)

    def __enter__(self) -> Any:
        entered = self._afi_inner.__enter__()
        return self if entered is self._afi_inner else entered

    def __exit__(self, *exc_info: Any) -> Any:
        try:
            return self._afi_inner.__exit__(*exc_info)
        finally:
            self._afi_scope.finish(None)

    def __del__(self) -> None:
        try:
            self._afi_scope.finish(None)
        except Exception:
            pass


class _TracedContextManager:
    """The span of a `@contextmanager` contract covers `__enter__` to `__exit__`."""

    def __init__(self, module: str, operation: str, original: Callable, args: tuple, kwargs: dict) -> None:
        self._module, self._operation = module, operation
        self._original, self._args, self._kwargs = original, args, kwargs
        self._scope: _Scope | None = None
        self._inner: Any = None
        self._token: Any = None

    def __enter__(self) -> Any:
        scope = _Scope(self._module, self._operation)
        self._scope = scope
        # the span stays current for the whole body: attach on enter, detach on exit
        try:
            if scope.span is not None:
                self._token = otel_context.attach(trace.set_span_in_context(scope.span))
        except Exception:
            self._token = None
        try:
            self._inner = self._original(*self._args, **self._kwargs)
            return self._inner.__enter__()
        except BaseException as caught:
            self._detach()
            scope.finish(caught)
            raise

    def _detach(self) -> None:
        if self._token is not None:
            try:
                otel_context.detach(self._token)
            except Exception:
                pass
            self._token = None

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        scope = self._scope
        try:
            suppressed = bool(self._inner.__exit__(exc_type, exc, tb))
        except BaseException as caught:
            self._detach()
            if scope is not None:
                scope.finish(caught)
            raise
        self._detach()
        if scope is not None:
            scope.finish(None if suppressed else exc)
        return suppressed


def _eligible(module_name: str, obj: object) -> bool:
    if not callable(obj) or isinstance(obj, type):
        return False
    if isinstance(obj, typing.NewType) or type(obj).__module__ in _TYPING_MODULES:
        return False
    alias = getattr(typing, "TypeAliasType", None)
    if alias is not None and isinstance(obj, alias):
        return False
    owner = getattr(obj, "__module__", None)
    package = module_name.rsplit(".", 1)[0]
    if not isinstance(owner, str) or not (owner == package or owner.startswith(package + ".")):
        return False
    try:
        return not getattr(obj, "__afi_traced__", False)
    except Exception:
        return False


def _wrap(module: str, attr: str, original: Callable) -> Callable:
    operation = f"{module}.{attr}"
    if inspect.isfunction(original) and inspect.isgeneratorfunction(getattr(original, "__wrapped__", None)):
        @functools.wraps(original)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            return _TracedContextManager(module, attr, original, args, kwargs)
    elif inspect.iscoroutinefunction(original):
        @functools.wraps(original)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:  # type: ignore[misc]
            scope = _Scope(module, attr)
            try:
                with scope.activate():
                    result = await original(*args, **kwargs)
            except BaseException as caught:
                scope.finish(caught)
                raise
            scope.finish(None)
            return result
    else:
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            scope = _Scope(module, attr)
            try:
                with scope.activate():
                    result = original(*args, **kwargs)
            except BaseException as caught:
                scope.finish(caught)
                raise
            return scope.adopt(result)

        functools.update_wrapper(wrapper, original)
        if not inspect.isfunction(original):
            for name in dir(original):
                if not name.startswith("_") and not hasattr(wrapper, name):
                    try:
                        setattr(wrapper, name, getattr(original, name))
                    except Exception:
                        pass
    wrapper.__afi_traced__ = True  # type: ignore[attr-defined]
    wrapper.__afi_span__ = operation  # type: ignore[attr-defined]
    return wrapper


def trace_contract(module_name: str) -> None:
    """Wrap, in place, every eligible public callable of an imported `modules.<m>.contract`."""
    matched = CONTRACT_PATTERN.match(module_name) if isinstance(module_name, str) else None
    if matched is None:
        raise ValueError("not a contract module name")
    module = sys.modules.get(module_name)
    if module is None:
        return
    name = matched.group(1)
    for attr, obj in list(vars(module).items()):
        if attr.startswith("_"):
            continue
        try:
            if _eligible(module_name, obj):
                setattr(module, attr, _wrap(name, attr, obj))
        except Exception:
            continue


class _TracingLoader(importlib.abc.Loader):
    def __init__(self, inner: Any) -> None:
        self._inner = inner

    def create_module(self, spec: Any) -> Any:
        return self._inner.create_module(spec)

    def exec_module(self, module: Any) -> None:
        self._inner.exec_module(module)
        try:
            trace_contract(module.__name__)
        except Exception:
            pass

    def __getattr__(self, name: str) -> Any:
        if name == "_inner":
            raise AttributeError(name)
        return getattr(self._inner, name)


class _ContractFinder(importlib.abc.MetaPathFinder):
    __afi_contract_finder__ = True

    def find_spec(self, fullname: str, path: Any = None, target: Any = None) -> Any:
        if not CONTRACT_PATTERN.match(fullname):
            return None
        spec = importlib.machinery.PathFinder.find_spec(fullname, path)
        if spec is None or spec.loader is None or not hasattr(spec.loader, "exec_module"):
            return None
        spec.loader = _TracingLoader(spec.loader)
        return spec


def install_contract_tracing() -> None:
    """Install the finder once and trace every contract already loaded. Idempotent."""
    if not any(getattr(finder, "__afi_contract_finder__", False) for finder in sys.meta_path):
        sys.meta_path.insert(0, _ContractFinder())
    for name in list(sys.modules):
        if CONTRACT_PATTERN.match(name):
            try:
                trace_contract(name)
            except Exception:
                pass
