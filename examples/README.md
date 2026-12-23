# AAEP reference implementations

Thirteen working implementations of the Agent Accessibility Event Protocol, in
four categories. They exist to be read and copied from, not to be depended on
as a library: AAEP is a specification, and the point of these is to show that
implementing it is a few hundred lines in your own codebase rather than a new
dependency.

All of them are the project's own. **No external organisation has adopted AAEP
yet**; see [`../governance/ADOPTERS.md`](../governance/ADOPTERS.md), whose
sections currently read "(none yet)".

---

## What is here

| Category | What it does | Count |
|---|---|---|
| [`producers/`](producers/) | Agents that emit AAEP events | 5 |
| [`subscribers/`](subscribers/) | Assistive technology that consumes them | 4 |
| [`bridges/`](bridges/) | Translation between AAEP and another protocol | 2 |
| [`extensions/`](extensions/) | Domain-specific additions to the core protocol | 2 |

Each folder has its own README listing what is in it. Each package has a
README with its install command, a usage example that was actually run, how to
run its tests, the specification chapters it implements, and its licence.

## Which one to start from

**Writing a producer**, meaning you have an agent and you want assistive
technology to understand it:

- Start with [`producers/python-minimal/`](producers/python-minimal/). It is
  the whole protocol in one readable file, with a mock LLM so it runs with no
  API key.
- If you use a framework, there is probably a closer fit:
  [LangChain](producers/python-langchain/),
  [the Anthropic SDK](producers/python-anthropic-sdk/),
  [Microsoft Agent Framework](producers/python-microsoft-agent-framework/).
- In TypeScript, use [`producers/typescript-minimal/`](producers/typescript-minimal/).

**Writing a subscriber**, meaning you build assistive technology or an
accessible interface:

- [`subscribers/cli-debug/`](subscribers/cli-debug/) prints events to a
  terminal. Start here: it is the smallest thing that receives AAEP.
- [`subscribers/web-subscriber-react/`](subscribers/web-subscriber-react/) is
  a React component that announces events through a live region.
- The [NVDA](subscribers/nvda-addon-prototype/),
  [Narrator](subscribers/narrator-bridge-prototype/),
  [VoiceOver](subscribers/voiceover-bridge-prototype/) and
  [Orca](subscribers/orca-bridge-prototype/) bridges are prototypes. Read them
  for the approach, not as production code: each one shows what its platform
  lets a subscriber do, and the four platforms differ more than the
  specification does.

**Bridging another protocol**: see [`bridges/`](bridges/).

**Adding domain-specific fields**: read
[`../guides/EXTENSIONS_GUIDE.md`](../guides/EXTENSIONS_GUIDE.md), then look at
[`extensions/`](extensions/) for two worked examples. You do not need
permission to write an extension.

## A note on risk classification

Every producer here treats a tool call with **no risk classification** as high
risk and irreversible, which routes it through the confirmation protocol. A
tool nobody has classified is not known to be safe, only unexamined, and
defaulting it to low risk means the confirmation safeguard never sees the calls
whose consequences nobody assessed.

If you copy from these examples, keep that default. Each producer has an
`allow_unclassified` option to turn it off, which logs a warning on every call
so the decision stays visible.

## Running everything

```bash
# Python packages, from the repository root
pip install -e ./conformance
pip install -e ./examples/producers/python-minimal

# Node packages
cd examples/producers/typescript-minimal && npm install && npm test
```

The conformance suite in [`../conformance/`](../conformance/) tests a producer
over the wire, which is the real check that an implementation works:

```bash
aaep-conformance producer --endpoint http://localhost:8080 --level 2
```

## License

Code here is MIT; see [`../LICENSE-MIT`](../LICENSE-MIT). The specification it
implements is CC-BY-4.0; see [`../LICENSE`](../LICENSE).
