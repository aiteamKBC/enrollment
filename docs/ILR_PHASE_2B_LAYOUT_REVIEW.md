# Programme Structure — ILR Configuration layout proposal

**Review status:** proposed; visual implementation awaits approval. This is a section of the existing Programme Structure programme detail, using its heading, tab navigation, panels, badges, buttons, type scale and spacing. It does not change the established Overview, Pricing breakdown, Cohorts, Curriculum or Reviews sections.

```text
Programme name                                      Programme code · Level · Status
Overview | ILR Configuration | Pricing breakdown | Cohorts | Curriculum | Reviews

ILR Configuration                                      Published v1 · Draft v2
Reporting defaults for future learner episodes.       [Save draft] [Review & publish]

Reporting defaults
Collection year [2026/27]    Funding model [36]       Programme type [25]
Standard [Search LARS standards]                       Effective from [date]
Source of funding [SOF code]                           Effective to [optional]
Delivery and monitoring defaults [Add FAM default]
    Type / Code / Effective applicability / Remove draft row

Learning aims                                           1 programme · 3 components
Programme aim
    ZPROG001 · Programme aim                            [Edit]
    Type 1 · FM36 · ProgType25 · applies to future learner episodes
    Default FAM rows, where applicable                  [Add default]

Component aims                                          [Add component aim]
    [LARS ref]  [Official title]  Type 3  [Validity]    [Edit] [Remove draft]
    [LARS ref]  [Official title]  Type 3  [Validity]    [Edit] [Remove draft]
    [LARS ref]  [Official title]  Type 3  [Validity]    [Edit] [Remove draft]

Validation
    Field-level messages in each editor; summary links to invalid rows.
    Draft can be incomplete. Publish stays disabled until template checks pass.

Version history
    v2 Draft · edited by staff · timestamp
    v1 Published · effective dates · publisher · immutable  [View version]
```

**Add/Edit Aim dialog:** opens from Programme Aim or a component row. Its heading states the aim role. It contains a LARS code/title search, selected official title and effective-date result, aim type, inherited funding model/programme type/standard context, and applicable default FAM child rows. A component's LARS code can be changed in a draft only. The primary action is **Save aim to draft**; errors appear beside fields and in a short dialog summary. Removing a component requires a draft and confirmation. A published version opens read-only.

**Publish review:** shows the exact proposed version, year, effective period, reporting defaults, programme aim and component list, followed by validation results and a **Publish version** action. Publication creates an immutable snapshot; existing learner records and their pinned template versions are untouched. New learner episodes may later pin this version explicitly.

**Responsive behaviour:** the existing programme tab bar wraps as it does today. The two-column defaults collapse to one column. Component rows become labelled stacked entries with Edit and Remove visible. Dialog content scrolls while its title and actions remain reachable. Focus returns to the triggering Add/Edit button when the dialog closes.

**Data boundary:** this section contains reporting *defaults* only. No learner financial transactions, negotiated price, personalised hours, outcome, employment record or learner-specific dates are entered here. Curriculum modules, KSBs and qualifications held by a learner are never inferred as component aims.

**Review requested:** confirm the placement of the ILR Configuration tab, the single-page section order, and the Add/Edit Aim dialog before visual implementation.
