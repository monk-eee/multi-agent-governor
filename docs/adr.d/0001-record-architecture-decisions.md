# 0001: Record architecture decisions

Status: Proposed

The audit report is consumed both by people and by a Copilot skill. A commit can show that a gate changed without explaining why the change was compatible with either consumer.

**Proposal:** Keep significant decisions with the code and link the observable contract or test that would show a decision was not being met. A release-only fix or editorial change should not require an ADR.

**Trade-off:** A short record takes time to review, but it gives future contributors a stable alternative to reconstructing a decision from chat. Maintainer acceptance is pending; this proposal does not add a blocking review policy.
