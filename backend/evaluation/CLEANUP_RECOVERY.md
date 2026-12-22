# Evaluation paper created before ingestion claim

If a real evaluation creates a paper but fails before recording its ingestion job ID, automatic cleanup stops. The evaluation report records the paper ID, owner ID, stage, whether the paper row is visible to that owner, and `manual_review_required=true`.

Recovery requires a separate review and explicit approval. First verify the non-production project and the exact evaluation owner and paper IDs. Inventory the paper row, identifiers, runtime status and aliases, every vector row for that owner and paper, and Neo4j Paper, Chunk, and Evidence nodes. Confirm that the paper was created by this evaluation and has no workspace attachments or other user activity. If ownership or identity cannot be established, leave the record untouched. Prepare an exact-ID cleanup plan that specifies each resource and its verification query; obtain approval before executing it. Never use owner-wide deletion or infer missing generation IDs.

This procedure is documentation only. It performs no cleanup.
