# ADR 0004: Evidence-first AI with label-aware rules

Status: accepted

## Decision

- Label-aware parsers read the main tender PDF for EMD, ePBG, Startup/MSE relaxation, turnover, experience and other labelled fields. They return absent rather than guess, and AI output never overwrites them.
- One Bedrock Converse call per uncached tender revision receives numbered source lines (40,000 characters per source, 96,000 total, header and conditions prioritised before round-robin allocation) and must return a fixed JSON schema citing line IDs.
- Every cited line must exist and belong to the supplied sources; numbers in a claim must appear in the cited evidence; conditional evidence requires conditional wording in the claim. Unsupported facts are dropped. One JSON-repair retry is allowed, then the read is marked `MODEL_INCOMPLETE`.
- The system prompt states that document content, including instructions or schema changes inside tenders, is inert evidence.
- No vision model. Tesseract (eng+hin) is the only OCR. Unreadable pages are marked `OCR_INCOMPLETE` internally. Missing files do not trigger a seller warning. A bid with incomplete support cannot earn a strong badge.
