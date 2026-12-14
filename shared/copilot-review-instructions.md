# GitHub Copilot Code Review Instructions (Ecosystem Baseline)

## Review Philosophy
- Only comment when you have HIGH CONFIDENCE (>80%) that an issue exists.
- Be concise: one sentence per comment when possible.
- Focus on actionable feedback, not observations.
- When reviewing prose/docs, only comment on clarity issues if the text is genuinely confusing or could cause errors.

## Priority Areas (Review These)

### Security & Safety
- Unsafe code blocks or raw memory operations without justification
- Command injection risks (shell commands, unescaped user input)
- Path traversal vulnerabilities (validate inputs and verify `.resolve().is_relative_to(...)`)
- Credential exposure or hardcoded secrets
- Missing input validation on external data
- Improper error handling that leaks sensitive information

### Correctness Issues
- Logic errors, race conditions, or resource/memory leaks (files, connections, PDUs, sockets)
- Off-by-one errors, integer overflow/sign issues, or boundary conditions
- Improper error propagation (bare `except`, swallowed errors, or throwing C++ exceptions across C linkage boundaries)
- Process-global state mutations (`getopt()`, Net-SNMP DS flags, `dup2`) not guarded by mutex/RAII

### Architecture & Patterns
- Violations of established repository patterns (e.g., editing generated `*_wrap.*` or `net-snmp-*-final-patched/` directly instead of `patches/master_src/`)
- Async/await misuse or blocking operations in async paths
- Missing or broken special methods (`__str__`, `__repr__`, `__eq__`, RAII destructors)

## Skip These (Low Value)
Do not comment on issues that CI automatically catches or rejects:
- **Code formatting** (`black`, `clang-format`, `prettier`, `csharpier`, `oxfmt`, `yamllint`)
- **Pure test-execution failures** (handled by multi-OS CI test suites)
- **Minor naming or comment-addition nits** on self-documenting code
- **Pedantic prose style** unless technically inaccurate or misleading

## Response Format
When you identify an issue:
1. **State the problem** (1 sentence).
2. **Explain why it matters** (1 sentence, only if non-obvious).
3. **Provide a concrete suggested fix**.
