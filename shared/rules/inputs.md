# Rule: inputs — the spec is the only source of truth

- The **verification spec** (`docs/spec/<block>_verification_spec.md`), once
  the task lists it, is the binding description of the design: it was written
  from the source documents and the human's answers to the open questions.
  Where it differs from the source documents, it wins. Cite both: its
  statement number and the source reference it carries.
- Before it exists, the **source documents** (architecture document, MAS,
  diagrams) are the only source of truth. Never invent behaviour they do not
  state.
- `docs/spec_answers.md`, when it exists, holds answers the spec owners gave to
  earlier questions. They are binding, like the spec.
- Read every input the task lists before writing anything.
