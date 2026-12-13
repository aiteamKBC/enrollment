# Phase 3A Edit ILR layout proposal

**Status:** awaiting layout review. This is an Operate interface within the existing Learner Profile. It uses the current profile tabs, cards, button styles, spacing, labels and form controls. The ILR and Extended ILR content remains backed by their existing wizard context, storage and signature rules.

```text
Learner Profile / ILR
Learner name                         Learner reporting reference: existing / needs review
[Overview] [Modules] [ILR] [Documents] ...

ILR overview
Current reporting year | existing ILR status | signed document status
Programme episodes: none / draft / previously reported       [Edit ILR]
Identity and placement issues appear as explicit review items.

Learner Profile / Edit ILR
Learner name · collection year · selected episode · unsaved/revision status
[ILR] [Admin] [Extended ILR]

ILR: existing learner details step, its original save/validation/signature behaviour.

Admin:
  Programme episodes [choose episode] [Create from published template]
  Source panel: confirmed programme, template version, provenance and reporting warnings
  Programme Aim  #1 · reference · completion state     [Expand] [Edit]
    Identity and start | Delivery and funding | End and outcome | Validation/history
  Component Aims                                     [Add draft aim]
    #2 · reference · completion state                 [Expand] [Edit]
    #3 · reference · completion state                 [Expand] [Edit]
  Child-record areas appear only when implemented in Phase 3B.

Extended ILR: existing extended step, its original save/validation/signature behaviour.
```

The Edit Aim surface is an inline expanded card on desktop and a full-width stack on narrow screens. It groups identity, start/delivery and end/outcome fields; contextual official-code controls and LARS search come from the shared Phase 2A APIs. Save and validation feedback stay attached to the aim. Reported or signed values display their source and require an authorised correction; draft removal is separate from historical retirement. The episode selector is always visible above aim cards. Empty, loading, conflict, unavailable and read-only states each explain the next action.

The existing profile route and URL tab state are reused. No parallel ILR or Extended ILR datastore, fake child-record editor, new top-level product area or Aptem visual styling is introduced. The profile overview and Admin source panel can be implemented while the detailed visual layout awaits approval; the Edit ILR visual treatment will be finalised only after review.
