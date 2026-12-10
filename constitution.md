# Project Constitution

- **Simplicity and minimal dependencies:** Favor small, readable implementations and official framework integrations. Add dependencies only when they directly support the educational goal.
- **Graph-based control flow:** Represent agent behavior as explicit nodes and transitions. Every loop must have a maximum iteration count and a documented termination condition.
- **Deterministic Temporal workflows:** Keep workflow code deterministic and independent of clocks, random values, I/O, and other environmental state. Use Temporal activities and signals for nondeterministic work.
- **Durable state and recovery:** Preserve progress at clear node boundaries. Execution must resume from durable state after crashes or interruptions, including long human approval pauses.
- **Safe retries and idempotency:** Configure bounded, intentional retries. External operations that may run more than once must use stable operation IDs or equivalent deduplication behavior.
- **Orchestration versus side effects:** Keep graphs and Temporal workflows focused on decisions and coordination. Perform network calls, LLM requests, storage writes, and other side effects in activities or clearly isolated adapters.
- **Testing and reproducibility:** Test branching, iteration limits, retry behavior, and recovery-critical paths with automated pytest tests. Mock external services and keep setup reproducible.
- **Clear English documentation:** Write code, comments, and documentation in clear English. Explain important architecture decisions and operational assumptions.
