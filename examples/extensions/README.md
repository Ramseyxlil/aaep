# AAEP extensions

An extension adds domain-specific fields and event types to AAEP without
changing the core protocol. These two are worked examples.

**You do not need permission to write an extension.** The mechanism is open by
design: pick a namespace, add your fields, and ship. Registration in
[`../../governance/EXTENSIONS_REGISTRY.md`](../../governance/EXTENSIONS_REGISTRY.md)
exists so namespaces do not collide and so implementers can find your work, not
as a gate you have to pass.

Read [`../../guides/EXTENSIONS_GUIDE.md`](../../guides/EXTENSIONS_GUIDE.md)
first.

---

## What is here

| Package | Install | Namespace |
|---|---|---|
| [`medical-hipaa/`](medical-hipaa/) | `pip install aaep-ext-medical-hipaa` | `medical:` |
| [`multilingual-african-languages/`](multilingual-african-languages/) | `pip install aaep-ext-african-languages` | Language support for Yoruba, Hausa and Igbo |

## The rule an extension must not break

A subscriber that has never heard of your namespace must still be able to use
the events. Everything an extension adds is additive, and nothing essential
may be expressible **only** in your namespace. A subscriber ignoring
`medical:` still receives `summary_normal` and the core lifecycle fields, so
it announces the event correctly, just without the clinical detail.

An extension that fails this is not a conforming AAEP extension.

## Defaults in the medical extension

An unmatched clinical tool is classified high risk **and irreversible**. In a
clinical setting an unclassified tool is as likely to be an order that cannot
be recalled as a lookup that can, so the default assumes the former.

## What the multilingual extension covers

Yoruba (`yo`), Hausa (`ha`) and Igbo (`ig`), with tone-mark preservation and
speech-pacing hints. The translation files are in `translations/`. Adding a
language means adding a file there, which is a genuinely useful contribution
and does not need an ACP.

## Specification

- [Chapter 7](../../spec/07-extensions.md): the extension mechanism and its rules
- [Chapter 11](../../spec/11-internationalization.md): the internationalization requirements
- [Chapter 10](../../spec/10-security.md): the privacy baseline the medical extension builds on

## License

MIT; see [`../../LICENSE-MIT`](../../LICENSE-MIT).
