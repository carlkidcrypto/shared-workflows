---
name: swig-cpp-bindings
description: >-
  Optimize and maintain SWIG (-builtin, -threads) C++/Python bindings and
  zero-allocation C++17 hot paths in carlkidcrypto repositories (e.g. ezsnmp).
  Covers native C slots (tp_str/tp_repr/tp_getset), %allowexception on %extend
  properties, scoped %nothread vs. I/O-mutex safety, %template container typemap
  ordering, SWIG_From_std_string surrogateescape parity, canonical public
  exception binding across %include modules, and gcov patch-coverage checks.
---

# SWIG (`-builtin`, `-threads`) & C++/Python Bindings Guide

Use this skill when authoring, optimizing, or reviewing SWIG `.i` interface files (`datatypes.i`, `sessionbase.i`, `netsnmpbase.i`, `exceptionsbase.i`) and performance-critical C++17 code (`datatypes.cpp`) in `ezsnmp` and sibling repositories.

---

## 1. Native Slots & Methods under SWIG `-builtin`

- SWIG `-builtin` **silently ignores `%pythoncode`** inside `%extend`.
- Register C-level slots and native `PyObject*` methods instead:
  ```swig
  %feature("python:slot", "tp_str", functype="reprfunc") Result::__str__;
  %feature("python:slot", "tp_repr", functype="reprfunc") Result::__repr__;
  ```
- For `__repr__`, prefer `PyUnicode_FromFormat("Class(field=%R, ...)", ...)` so quoting/escaping matches Python `!r` identically.
- For `to_dict()`, construct a native `PyDict_New()` in C++ and enforce strict `Py_DECREF` / `Py_XDECREF` cleanup on every error path (verify 0 leaks under Valgrind).

---

## 2. Scoped `%nothread` & Mutex Safety under SWIG `-threads`

- **`%nothread ClassName;` does NOT propagate** to class members or synthesized default constructors/destructors. Always wrap `%include` and `%extend` blocks explicitly and restore default threading afterward:
  ```swig
  %nothread;
  %nothread Result::Result;
  %nothread Result::~Result;
  %include "../include/datatypes.h"
  %extend Result { ... }
  %clearnothread;
  ```
- **Never apply `%nothread` to C++ setters that acquire a mutex held across blocking I/O** (for example, `SnmpV3SetterGuard` acquiring `g_snmp_v3_operation_mutex`). Waiting on an I/O-contended lock while holding the Python GIL stalls all other Python threads for the duration of the network request/retry.
- **Always apply `%nothread` to `%extend` methods returning `PyObject*`** (e.g., `Result::to_dict()`): without `%nothread`, SWIG `-threads` releases the GIL (`SWIG_PYTHON_THREAD_BEGIN_ALLOW`) before entering C++, causing `PyDict_New()` / CPython C-API calls to crash with `SIGSEGV`.
- **Verification**: Always grep the generated `*_wrap.cpp` (`ezsnmp_datatypes.cpp`, `ezsnmp_sessionbase.cpp`) to verify `SWIG_PYTHON_THREAD_BEGIN_ALLOW` is omitted on pure in-memory accessors and retained on blocking I/O and mutex-guarded setters.

---

## 3. Custom `std::vector<T>` Typemaps & `%template` Ordering

- Instantiating `%template(_result_list) std::vector<Result>;` or `%template(_string_list) std::vector<std::string>;` **after** custom `%typemap(in/out/typecheck)` rules silently overwrites them with `std_vector.i` defaults.
- **Required Pattern**:
  1. Wrap custom container typemaps in a reusable `%define` macro (e.g., `EZSNMP_FAST_VECTOR_TYPEMAPS`).
  2. Invoke the macro **after** `%template(...)` in every `.i` module that instantiates those templates (`sessionbase.i`, `netsnmpbase.i`).
  3. On `%typemap(out) std::vector<Result>`: pre-allocate `PyTuple_New(n)` and move-construct (`new Result(std::move($1[i]))`) with `PyTuple_SET_ITEM` to avoid deep-copying `std::string` members.
  4. On `%typemap(in) const std::vector<std::string>&`: use `PySequence_Fast` + `temp.reserve(n)` + `PyUnicode_AsUTF8AndSize` (and handle `bytes`), pair with `%typemap(typecheck, precedence=SWIG_TYPECHECK_VECTOR)` rejecting single `str`/`bytes` (preserving `std::string const&` overload dispatch), and **override `%typemap(freearg)`** as a no-op for stack-allocated `temp` vectors.
  5. **Verification**: Inspect generated `*_wrap.cpp` to confirm `new Result(std::move(` and `PySequence_Fast` are actually emitted.

---

## 4. Native `tp_getset` Properties & `%allowexception`

- SWIG disables `%exception` for member-variable / `%extend` property accessors (`tp_getset`) by default. Whenever a property getter or setter can throw C++ exceptions (e.g., `ParseErrorBase` from `populate_args()`), **always add `%allowexception Class::Prop;`** or C++ exceptions will abort Python instead of raising a catchable exception.
- When backwards compatibility with direct `_get_*` / `_set_*` methods must be preserved (e.g., `ezsnmp` issue `#656`), do **not** use `<attribute.i>`'s `%attribute` (which `%ignore`s the underlying getters/setters). Define a custom macro instead:
  ```swig
  %define EZSNMP_SESSION_ATTR(Type, Name, Getter, Setter)
  %allowexception SessionBase::Name;
  %extend SessionBase {
      Type Name;
  }
  %{
  #define SessionBase_##Name##_get(self_) ((self_)->Getter())
  #define SessionBase_##Name##_set(self_, val_) ((self_)->Setter(val_))
  %}
  %enddef
  ```
- Always add a Python regression test exercising a throwing property setter and verify `_wrap_Class_Prop_set` in `*_wrap.cpp` contains the `%exception` `try`/`catch` block.
- **`PyObject*` `%extend` Properties for Container Fields (`std::vector<std::string>`)**:
  - Do not pass `std::vector<std::string>` directly to `EZSNMP_SESSION_ATTR(...)` (SWIG expects a raw pointer proxy rather than native Python `list[str]`). Instead, write a `%extend` `PyObject*` getter/setter using shared C++ helpers (`PyList_New` / `PySequence_Fast`) and **always add `%nothread Class::Prop;`** alongside `%allowexception Class::Prop;` — omitting `%nothread` releases the GIL before calling CPython C-API functions and crashes with `SIGSEGV`.
  - When replacing a C++ struct member on `SessionOptions` with a `%extend` `PyObject*` property, put `%ignore Struct::field;` *before* `%include` and restore it with `%rename("%s") Struct::field;` immediately *before* `%extend Struct { PyObject* field; }` *after* `%include`.

---

## 5. String Encoding Parity (`SWIG_From_std_string`)

- Never use strict UTF-8 `PyUnicode_FromStringAndSize` in custom C++→Python string typemaps when inputs can contain arbitrary raw `bytes`.
- Reuse `SWIG_From_std_string(s)` (declaring `fragment=SWIG_From_frag(std::string)` on the typemap) so non-UTF-8 bytes follow SWIG's standard `surrogateescape` policy (`\udcff`) consistently across all bindings.

---

## 6. Canonical Public Exceptions Across `%include`d Modules

- When multiple SWIG modules `%include "exceptionsbase.i"`, each compiled module has its own `static PyObject*` pointers.
- Bind those pointers in `%init` by importing the canonical public Python module (`PyImport_ImportModule("<pkg>.exceptions")` + `PyObject_GetAttrString`) with a `PyErr_NewException` fallback if imported standalone.
- This ensures C++ raises the exact public Python exception classes directly from `%exception`, eliminating Python `try/except Exception: _handle_error(e)` wrappers on hot paths.

---

## 7. Zero-Allocation C++17 Hot Paths & `gcov` Coverage

- Avoid compiling `std::regex` or constructing `std::stringstream` per SNMP varbind or per hex byte; prefer `std::string_view` scanning and inline hex-nibble lookup tables.
- Hand-written C++ parsers introduce explicit branches (lowercase/uppercase hex, 2nd-nibble errors, leading whitespace, unclosed delimiters). Always verify branch coverage with `gcov` and add GoogleTest cases in `cpp_tests/` before pushing so `codecov/patch` stays at 100%.

---

## 8. Reproducible Microbenchmark Script

Run [scripts/bench_swig_ezsnmp.py](scripts/bench_swig_ezsnmp.py) inside an isolated built `ezsnmp` worktree to record before/after timings for PR comments:

```bash
python3 plugins/carlkidcrypto-devtools/skills/swig-cpp-bindings/scripts/bench_swig_ezsnmp.py --iterations 50000
```

## POSIX `STDERR_FILENO` Capture & Patch Coverage (`StderrCaptureGuard`)

- **Call `dup(STDERR_FILENO)` Before `pipe()`**: When temporarily redirecting `STDERR_FILENO` (fd 2) to a pipe, always duplicate `STDERR_FILENO` *before* calling `pipe(m_pipe)`. If fd 2 is closed, POSIX `pipe()` allocates fd 2 for `m_pipe[0]`, causing a subsequent `dup(STDERR_FILENO)` to succeed unexpectedly and leaving error-fallback branches unreachable in `codecov/patch`.
- **Single `close_fd(int &fd) noexcept` Helper**: Unify per-fd cleanup into one helper called by the constructor, `restore_stderr_fd()`, `restore_and_read()`, and destructor to avoid redundant uncovered cleanup branches.
- **Verify Uncovered Lines Locally Before Pushing**: Run `xcrun llvm-cov gcov -b` on Meson `--coverage` `.gcno` files and grep `#####` in the modified line range to confirm 100% patch coverage before pushing.
- **Verify C++17 + 4-Language SWIG Wrapper Generation Cleanly**: Run `scripts/verify_swig_multilang.py` (`--repo`, `--cpp-source`, `--base-interface`, `--go-interface`, `--languages python,javascript,csharp,go`) to compile-check C++17 sources and generate wrappers in a clean temporary directory without polluting the worktree.

---

## 9. Cross-Language SWIG & Binary ABI Guardrails

- **Declaration Order in `.i` Files**: SWIG processes declarations sequentially while `%{...%}` is copied verbatim into C++ only. Declare `%include <exception.i>`, global `%exception` (for *all* targets—Python, Node.js N-API, C#, Go—never Go-only), and language typemaps **above** `%include "<header>.hpp"`, and instantiate `%template(...)` for header types **after** `%include "<header>.hpp"` without duplicating `%include`.
- **Source-Level vs. Binary ABI Contracts**: `std::string`, `std::vector`, and C++ classes are SWIG-friendly source-level contracts for a matched compiler/stdlib toolchain—never describe them as binary ABI-stable across `libstdc++`/MSVC versions or compiler flags (require a pure C ABI with opaque handles for binary ABI stability).
- **Net-SNMP Process-Global State Across Bindings**: Statically linking Net-SNMP into multiple native bindings loaded in the same process does *not* prevent collisions—it embeds duplicate copies of process-global state. Recommend one shared Net-SNMP runtime per process or process isolation.
- **Total `%exception` Catch, `<exception>` Prologue & `-threads` Flag Parity**: Always include `<exception>` explicitly in `%{ ... %}` whenever `%exception` catches `std::exception`, add a `catch (...)` fallback so non-`std::exception` throws cannot unwind across FFI boundaries, and pass `-threads` (`swig -c++ -python -threads`) whenever `%thread;` is used for GIL release.
- **SWIG `<stdint.i>` Global `int64_t` & Node-API Precision**: `%include <stdint.i>` declares fixed-width aliases in the global namespace (not `std::int64_t`), so use `#include <stdint.h>` + `int64_t` in SWIG-parsed C++ headers. In Node-API, default 64-bit typemaps convert through JavaScript `Number` (53-bit safe integer precision, `<= 9.0e15`); use strings or `BigInt` whenever full 64-bit precision (e.g., SNMP `Counter64`) is required.
