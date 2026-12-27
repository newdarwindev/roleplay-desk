"use strict";

// One set of talking points per starter question and follow-up.
window.PRACTICE_ANSWER_OUTLINES = {
  "ai-system-design": [
    [
      [
        "Version each passage. Filter by permissions and product version before retrieval.",
        "Combine keyword and vector search, rerank hits and fit distinct passages into context.",
        "Verify each claim against its cited span. Clarify unknown versions.",
      ],
      [
        "Serve unchanged sections from a consistent snapshot. For updates, use current keyword search or abstain.",
        "Combine jobs by version and track the age of the oldest unindexed change.",
      ],
      [
        "Measure citation precision and coverage separately.",
        "Replay fixed candidates across reranking and context limits.",
      ],
    ],
    [
      [
        "The model proposes a tool call. The workflow checks identity and eligibility.",
        "Have a person review costly or ambiguous writes. Store each operation and its idempotency key.",
        "After a timeout, check the operation before retrying. Hand off the last verified state.",
      ],
      [
        "Record unknown outcome and stop automatic writes.",
        "Reconcile history or get operator confirmation before resuming.",
      ],
      [
        "Bind approval to the request and order version.",
        "Check both again before dispatch. An address change requires fresh approval.",
      ],
    ],
    [
      [
        "Have people label correctness, supporting evidence and escalation on a fixed test set.",
        "Resolve disagreements and calibrate the judge per task type. Check false approvals.",
        "Replay identical cases. Check quality, tail latency and total cost before release.",
      ],
      [
        "The baseline is $60/90, or $0.67 per resolution. The alternative is $48/60, or $0.80.",
        "Compare matched case mix and unresolved human work.",
      ],
      [
        "Hide model names and swap answer order. Compare the judge with human preferences.",
        "Check false approvals by length band. Recalibrate on separate holdout.",
      ],
    ],
    [
      [
        "Limit interactive work. Give long jobs stable IDs and persistent state.",
        "Separate queues and worker budgets. Trace the model and index versions.",
        "Track queue age, failures, latency and cost. Keep a compatible rollback version.",
      ],
      [
        "Three workers handle 6 jobs per second. With two, the backlog grows by 120 jobs a minute.",
        "A third worker stops growth. A fourth clears two queued jobs per second.",
      ],
      [
        "Deploy readers that understand both formats. Write the new format alongside the old.",
        "Switch versions gradually. Keep the old snapshot for rollback and ongoing reads.",
      ],
    ],
  ],
};
