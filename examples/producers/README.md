# AAEP producers

A producer is anything that emits AAEP events: an agent, or the framework
integration that wraps one. These five are the reference producers.

A producer's job is small. At each lifecycle point, emit an event. The
protocol carries it; the subscriber turns it into speech, braille, or whatever
the user needs.

---

## What is here

| Package | Install | What it is |
|---|---|---|
| [`python-minimal/`](python-minimal/) | `pip install aaep-minimal-producer` | The whole protocol in one readable module, with a mock LLM so it runs with no API key. Start here. |
| [`typescript-minimal/`](typescript-minimal/) | `npm install @aaep/typescript-producer` | The same thing in TypeScript. |
| [`python-langchain/`](python-langchain/) | `pip install aaep-langchain-producer` | A LangChain `BaseCallbackHandler` that emits AAEP from an existing chain or agent. |
| [`python-anthropic-sdk/`](python-anthropic-sdk/) | `pip install aaep-anthropic-sdk-producer` | A wrapper around the Anthropic SDK's tool-use loop. Runs in mock mode with no API key. |
| [`python-microsoft-agent-framework/`](python-microsoft-agent-framework/) | `pip install aaep-maf-producer` | Middleware for Microsoft Agent Framework. |

All five share the emitter in `python-minimal`, so the event shapes and the
safety rules are identical across them. Fixing a bug in one fixes it in all.

## The part that matters most

Every one of these gates tool calls that are **irreversible or high risk**
behind the confirmation protocol, and treats a tool with **no classification**
as both. That default is the point: an unclassified tool is unexamined, not
safe, and assuming otherwise means the confirmation never fires for the calls
nobody checked.

Each producer accepts `allow_unclassified` to restore the permissive default.
It logs a warning on every unclassified call, because switching off a safety
control should be visible in the logs of whoever did it.

To declare a tool genuinely safe, name it: `ToolDescriptor(risk_level="low",
irreversible=False)` in the minimal producers, `low_risk_tools={"..."}` in the
Anthropic and Microsoft adapters, or `tool_risk_overrides={"...": "low"}` in
the LangChain handler.

## Testing a producer

Run the conformance suite against it over the wire. That is the only check
that proves a producer works, as opposed to proving its unit tests pass:

```bash
pip install aaep-conformance
aaep-conformance producer --endpoint http://localhost:8080 --level 2
```

Levels are defined in [`../../spec/09-conformance.md`](../../spec/09-conformance.md).

## Specification

- [Chapter 3](../../spec/03-event-envelope.md): the envelope every event carries
- [Chapter 4](../../spec/04-core-event-types.md): the twelve core event types
- [Chapter 6](../../spec/06-confirmation-protocol.md): the confirmation protocol
- [Implementer's Guide](../../guides/IMPLEMENTERS_GUIDE.md): the patterns these follow

## License

MIT; see [`../../LICENSE-MIT`](../../LICENSE-MIT).
