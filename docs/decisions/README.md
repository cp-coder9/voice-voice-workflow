# Architecture Decision Records (ADRs)

This folder contains Architecture Decision Records documenting significant technical decisions for the voice-voice-workflow project.

## What is an ADR?

An ADR captures the context, decision, and consequences of an architecturally significant decision. They help:
- Document the "why" behind technical choices
- Onboard new team members
- Revisit decisions when context changes

## ADR Index

| ADR | Title | Status | Date |
|-----|-------|--------|------|
| [ADR-001](ADR-001-nim-migration.md) | Migration from Riva SDK to NVIDIA NIMs | Accepted | 2026-01-04 |
| [ADR-002](ADR-002-gpu-partitioning.md) | GPU Partitioning Strategy for ASR/TTS NIMs | Proposed | 2026-01-04 |
| [ADR-003](ADR-003-conversation-memory.md) | Conversation Memory with Redis Session Store | ✅ Implemented (v1.4.0) | 2026-01-07 |

## ADR Template

When adding a new ADR, use this structure:

```markdown
# ADR-XXX: Title

**Status**: Proposed | Accepted | Deprecated | Superseded  
**Date**: YYYY-MM-DD  
**Decision Makers**: Team/Person  

## Context
What is the issue that we're seeing that is motivating this decision?

## Decision Drivers
What factors are important for this decision?

## Considered Options
What options did we consider?

## Decision
What is the change that we're proposing and/or doing?

## Consequences
What are the positive, negative, and neutral effects?
```

## Naming Convention

- Format: `ADR-XXX-short-title.md`
- Number: Sequential, zero-padded to 3 digits
- Title: Lowercase, hyphen-separated

