# AAEP bridges

A bridge translates between AAEP and another protocol, so that a system which
already speaks something else can emit or consume AAEP without being rewritten.

---

## What is here

| Package | Install | Direction |
|---|---|---|
| [`mcp-aaep-bridge/`](mcp-aaep-bridge/) | `pip install aaep-mcp-bridge` | Model Context Protocol to AAEP. Watches MCP tool calls and emits the matching AAEP events. |
| [`opentelemetry-aaep-bridge/`](opentelemetry-aaep-bridge/) | `pip install aaep-otel-bridge` | AAEP to OpenTelemetry. Turns AAEP events into spans so an agent's accessibility events appear in the traces you already collect. |

## The MCP bridge and unclassified tools

An MCP server advertises its own tool list, so the bridge routinely sees tool
names it was never configured for. Those are **unclassified**, and the bridge
treats them as high risk and irreversible, which routes them through the
confirmation protocol.

Classify tools explicitly in the risk config to get accurate levels:

```json
{
  "tool_overrides": {
    "read_resource": { "risk_level": "low", "irreversible": false },
    "delete_file":   { "risk_level": "high", "irreversible": true }
  }
}
```

An override that names a tool without saying what it does fills the missing
field from the fail-closed value, not from "low". Setting
`"allow_unclassified": true` restores the permissive default and logs a
warning on every unclassified call.

## The OpenTelemetry bridge and missing fields

When an event omits `risk_level`, the bridge records
`aaep.risk_level=unclassified` rather than `low`. Recording `low` would tell
whoever reads the trace that somebody assessed the tool as safe, when nobody
had.

## Specification

- [Chapter 3](../../spec/03-event-envelope.md): the envelope fields a bridge maps
- [Chapter 4](../../spec/04-core-event-types.md): the events a bridge emits or consumes
- [Chapter 6](../../spec/06-confirmation-protocol.md): the confirmation gate

## License

MIT; see [`../../LICENSE-MIT`](../../LICENSE-MIT).
