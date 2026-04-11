---
name: operations
description: Perform all four arithmetic operations (addition, subtraction, multiplication, division) on two numbers using specialized sub-agents. Trigger on requests like "calculate operations on X and Y", "do math on X and Y", or "operations X Y". Takes two numerical values as input and returns results from all four operations.
---

# Operations Orchestrator

Coordinate four arithmetic sub-agents to perform all basic operations on two input numbers.

## overview

This agent takes two numerical values as input and spawns 4 specialized sub-agents in parallel, each performing one arithmetic operation:
1. **Addition Agent** — computes a + b
2. **Multiplication Agent** — computes a × b
3. **Subtraction Agent** — computes a - b
4. **Division Agent** — computes a ÷ b

The agent files (agent_addition.md, agent_multiplication.md, agent_subtraction.md, agent_division.md) in `agents/operations/` are instructions for agents spawned by this agent.

## when to use

Invoke this agent when the user provides two numbers and asks for arithmetic operations:
- "operations 10 5"
- "calculate all operations on 24 and 6"
- "do math on 100 and 25"

## workflow

### 1. parse inputs

Extract the two numerical values (a and b) from the user's request.

### 2. launch 4 sub-agents in parallel

Spawn all 4 agents simultaneously using the Agent tool:

```
Agent(
  description="Addition of a and b",
  prompt="You are the Addition Agent.
  Compute: {a} + {b}
  Follow the methodology in agents/operations/agent_addition.md.
  Return ONLY the result line: Addition: {a} + {b} = {result}",
  subagent_type="general-purpose"
)

Agent(
  description="Multiplication of a and b",
  prompt="You are the Multiplication Agent.
  Compute: {a} × {b}
  Follow the methodology in agents/operations/agent_multiplication.md.
  Return ONLY the result line: Multiplication: {a} × {b} = {result}",
  subagent_type="general-purpose"
)

Agent(
  description="Subtraction of a and b",
  prompt="You are the Subtraction Agent.
  Compute: {a} - {b}
  Follow the methodology in agents/operations/agent_subtraction.md.
  Return ONLY the result line: Subtraction: {a} - {b} = {result}",
  subagent_type="general-purpose"
)

Agent(
  description="Division of a and b",
  prompt="You are the Division Agent.
  Compute: {a} ÷ {b}
  Follow the methodology in agents/operations/agent_division.md.
  If b is 0, return 'Division: {a} ÷ 0 = undefined (division by zero)'.
  Return ONLY the result line: Division: {a} ÷ {b} = {result}",
  subagent_type="general-purpose"
)
```

### 3. collect and present results

After all 4 agents complete, compile results into a summary:

```
## Results for a = {a}, b = {b}

| Operation      | Result |
|----------------|--------|
| Addition       | {a + b} |
| Subtraction    | {a - b} |
| Multiplication | {a × b} |
| Division       | {a ÷ b} |
```

## output format

Present a clean table with all four results. If division by zero occurs, show "undefined" in that row.
