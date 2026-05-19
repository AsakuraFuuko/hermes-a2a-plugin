---
name: a2a-agent-calling
description: Guide for calling external A2A agents — when to use, available peers, examples, troubleshooting
tags: [a2a, multi-agent, interoperability]
version: 3.0.0
---

# A2A Agent Calling Guide

## Available Tools

| Tool | Description |
|------|-------------|
| `call_a2a_agent` | Call an external A2A agent and get its response |
| `discover_agent_card` | Discover an agent's capabilities via its Agent Card |

## When to use `call_a2a_agent`

Use this tool when:

1. **User asks a specific agent to do something** — Some agents have specialized capabilities like memory-core, multi-agent routing, or workspace plugins
2. **You need another A2A-compatible agent's specialty** — Each agent may have different tools, knowledge, or configurations
3. **Task requires cross-agent collaboration** — Complex workflows that benefit from multiple agents working together
4. **User explicitly requests another agent** — Any explicit mention of another agent by name
5. **Multi-turn conversation needed** — Use `session_id` to maintain context across multiple calls

## Available Peers

| Name | Endpoint | Capabilities | Auth Required |
|------|----------|--------------|---------------|
| `example-agent` | `http://127.0.0.1:18800` | memory-core, multi-agent-routing | Yes (Bearer token from `A2A_DEFAULT_TOKEN`) |

**Note**:
- Use `peer_name='example-agent'` to call the configured peer (recommended)
- Or use `discover_agent_card` to fetch the latest capabilities of any peer

## Performance Expectations

| Query Type | Expected Time | Example |
|------------|---------------|---------|
| **Simple greeting** | ~5 seconds | "你好" |
| **Agent Card discovery** | ~1 second | `discover_agent_card()` |
| **Memory query** | ~20 seconds | "投資偏好是什么" |
| **System status** | ~30 seconds | "cron job 状态" |
| **Complex analysis** | ~90 seconds | "查看系统状态" |
| **Multi-turn (with session_id)** | ~60-120 seconds per turn | 连续对话 |

**Timeout**: 180 seconds (configured in `a2a_tools.py`)

## Example Usage

### Basic call using peer_name (recommended)

```python
call_a2a_agent(
    peer_name='example-agent',
    task_query='请帮我分析今天的系统状态'
)
```

### Multi-turn conversation with session_id (for context)

```python
import uuid

# Turn 1: Create session
session_id = f"analysis-{uuid.uuid4().hex[:8]}"
result1 = call_a2a_agent(
    peer_name='example-agent',
    task_query='我想了解示例账户的系统状态',
    session_id=session_id
)

# Turn 2: Reuse session_id (maintains context)
result2 = call_a2a_agent(
    peer_name='example-agent',
    task_query='哪只股票亏得最多？',
    session_id=session_id  # ✅ Remembers turn 1
)

# Turn 3: Continue conversation
result3 = call_a2a_agent(
    peer_name='example-agent',
    task_query='那应该怎么处理？',
    session_id=session_id  # ✅ Remembers turns 1-2
)
```

**Why use session_id?**
- ✅ Remote agent remembers previous messages
- ✅ Context is maintained across calls
- ✅ More natural conversation flow
- ✅ Avoids repeating context in each query

### Basic call using agent_address

```python
call_a2a_agent(
    agent_address='http://127.0.0.1:18800',
    task_query='请帮我分析今天的系统状态',
    token='your-bearer-token'
)
```

### Discover agent capabilities (recommended for new peers)

Before calling a new peer, discover its capabilities:

```python
discover_agent_card(
    agent_address='http://127.0.0.1:18800'
)
```

Returns:
```json
{
  "success": true,
  "card": {
    "name": "ExampleAgent A2A Gateway",
    "capabilities": {"streaming": true, ...},
    "skills": [...]
  }
}
```

### Without explicit token (uses env var)

```python
call_a2a_agent(
    agent_address='http://127.0.0.1:18800',
    task_query='What is the current status of the memory-core dreaming cron job?'
)
```

The token defaults to `A2A_DEFAULT_TOKEN` environment variable if not provided.

## Response Format

The tool returns a JSON string:

**Success:**
```json
{
  "success": true,
  "agent_address": "http://127.0.0.1:18800",
  "peer_name": "example-agent",
  "session_id": "test-session-ff0ff3dc",  // Only if provided
  "response": "Agent's response text..."
}
```

**Error:**
```json
{
  "success": false,
  "error": "Authentication failed: 401"
}
```

## Troubleshooting

### Connection refused

**Symptom:** `Network error: Connection refused`

**Causes:**
- Peer gateway is not running
- Wrong port (default is 18800)
- Firewall blocking localhost

**Fix:**
```bash
# Check if peer is running
curl http://127.0.0.1:18800/.well-known/agent-card.json

# Check service status via slash command
/a2a server status
```

### Authentication failed (401)

**Symptom:** `Authentication failed: 401`

**Causes:**
- Token is wrong or expired
- Token not provided

**Fix:**
1. Verify token in env: `echo $A2A_DEFAULT_TOKEN`
2. Update in `.env` if needed
3. Re-run the A2A call with correct token

### Timeout

**Symptom:** `Network error: Timeout`

**Causes:**
- Remote agent is busy processing (common for complex queries)
- Network latency
- Query requires file I/O (e.g., analysis analysis)

**Fix:**
- ✅ **Timeout is now 180 seconds** (increased from 60s)
- Retry once (tool has built-in retry with exponential backoff)
- For analysis queries, expect 60-120 seconds
- If persistent, check remote agent logs

**Performance Tips:**
| Query Type | Expected Time | Action if Slower |
|------------|---------------|------------------|
| Simple greeting | ~5s | Check connection |
| Memory query | ~20s | Normal, wait |
| Complex analysis | ~90s | Normal, wait |
| >180s | Timeout | Check remote agent |

### Empty response

**Symptom:** `(No response from remote agent)`

**Causes:**
- Remote agent returned empty message
- Response format mismatch

**Fix:**
- Check remote agent logs
- Verify A2A protocol version compatibility

### Session context lost

**Symptom:** Remote agent doesn't remember previous messages in multi-turn conversation

**Causes:**
- `session_id` not provided in subsequent calls
- Session expired (long idle time)

**Fix:**
```python
# Turn 1
result1 = call_a2a_agent(..., session_id=session_id)
data1 = json.loads(result1)

# Turn 2: MUST reuse session_id
result2 = call_a2a_agent(
    ...,
    session_id=session_id  # ✅ Required for context
)
```

## Best Practices

1. **Use peer_name when possible** — Simpler and uses configured authentication
2. **Be specific in task_query** — Clear, focused questions get better responses
3. **Include context when needed** — If the task requires background, provide it in the query
4. **Handle errors gracefully** — If A2A call fails, inform the user and suggest alternatives
5. **Don't overuse** — Only call when genuinely needed; avoid unnecessary cross-agent calls
6. **Discover first** — Use `discover_agent_card` before calling a new peer to understand its capabilities
7. **Use session_id for multi-turn** — Essential for conversations with 3+ turns
8. **Set expectations** — Inform users that complex queries take 1-2 minutes
9. **Plan for timeout** — Detailed analysis queries need 90+ seconds, don't interrupt
10. **Test incrementally** — Start with simple queries, then test complex ones

## Architecture

```
Hermes Agent                         Peer Agent
     |                                    |
     |--- call_a2a_agent() -------------->|
     |    POST /a2a/jsonrpc               |
     |    {"message": {"parts": [...]}}   |
     |    {"sessionId": "..."} (optional) |
     |                                    |
     |<--- Response ----------------------|
     |    {"result": {"message": {...}}}  |
     |    {"sessionId": "..."} (returned) |
     |                                    |
```

**Protocol:** Native A2A v1 JSON-RPC over HTTP, with v0.3 compatibility when needed
**Message Format:** v1 peers prefer `{"text": "..."}` parts; legacy peers may still use flat compat parts
**Session Support:** `sessionId` parameter for multi-turn conversations

## Testing Methodology

### Systematic Testing Approach

When validating A2A functionality, test in this order:

1. **Basic connectivity** (~5s)
   ```python
   call_a2a_agent(peer_name='example-agent', task_query='你好')
   ```

2. **Agent Card discovery** (~1s)
   ```python
   discover_agent_card(agent_address='http://127.0.0.1:18800')
   ```

3. **Simple memory query** (~20s)
   ```python
   call_a2a_agent(peer_name='example-agent', task_query='偏好设置是什么')
   ```

4. **Complex query** (~90s)
   ```python
   call_a2a_agent(peer_name='example-agent', task_query='查看系统状态')
   ```

5. **Multi-turn conversation** (~60-120s per turn)
   ```python
   session_id = f"test-{uuid.uuid4().hex[:8]}"
   # Turn 1
   result1 = call_a2a_agent(..., session_id=session_id)
   # Turn 2 (reuse session_id)
   result2 = call_a2a_agent(..., session_id=session_id)
   # Turn 3 (reuse session_id)
   result3 = call_a2a_agent(..., session_id=session_id)
   ```

### Success Criteria

| Test | Expected Result | Max Time |
|------|-----------------|----------|
| Connectivity | `success: true` | 10s |
| Discovery | Agent Card JSON | 5s |
| Memory query | Relevant answer | 30s |
| Detailed analysis | Detailed analysis | 120s |
| Multi-turn | Context maintained | 180s/turn |

### Common Pitfalls

1. **Timeout too short** - Default 60s is insufficient for analysis (needs 90s+)
2. **Missing session_id** - Multi-turn loses context without it
3. **Unclear queries** - Vague questions get vague answers
4. **Impatience** - Complex queries need 1-2 minutes, don't interrupt

## Related

- Plugin config: `~/.hermes/plugins/a2a/config.yaml`
- Server config reference: `~/.hermes/plugins/a2a/SERVER_CONFIG.md`
- Test guide: `~/.hermes/plugins/a2a/TESTING.md`
