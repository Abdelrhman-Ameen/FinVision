# RAG Chat Request: UML State Diagram

Project: Egyptian Startup Intelligence System / FinVision
Scope: the lifecycle of a single RAG chat request (GUI + backend)
Related issues: [#1 Draw the system state diagram](https://github.com/Abdelrhman-Ameen/FinVision/issues/1), [#9 Let users retry a failed chat request](https://github.com/Abdelrhman-Ameen/FinVision/issues/9)

## 1. Diagram

![RAG Chat Request UML State Diagram](rag-chat-request.png)

## 2. States

| State | Meaning | GUI behavior |
|---|---|---|
| Idle | Waiting for a question | Input enabled, send enabled |
| Submitted | Question accepted and locked | Input disabled, retry/send disabled |
| Processing (composite) | Backend is working on the request | Loading indicator, controls disabled |
| Retrieving | Searching the knowledge base for sources | Part of Processing |
| Generating | LLM drafts the answer with citations | Part of Processing |
| Answered | Answer with sources and dates shown | Input re-enabled for a new question |
| Insufficient evidence | Retrieval found too little support, so no answer is given | Message shown, input re-enabled |
| Error | Request failed (timeout, retrieval failure, LLM/API failure) | Retry action shown |

## 3. Transitions

| From | Event | To | Notes |
|---|---|---|---|
| (start) | app/chat opened | Idle | Initial state |
| Idle | submit | Submitted | User sends a question |
| Submitted | dispatch | Processing | Request sent to the backend |
| Retrieving | evidence ok | Generating | Enough relevant sources found |
| Retrieving | no evidence | Insufficient evidence | Normal outcome, not an error |
| Generating | success | Answered | Successful response |
| Processing | failure | Error | One transition covers failure in either step |
| Error | retry | Submitted | Reuses the original question |
| Answered | new question | Idle | Reset input |
| Insufficient evidence | new question | Idle | Reset input |

## 4. Retry behavior (from issue #9)

- Show a retry action after a failed request and reuse the original question.
- Keep the action disabled while a request is in flight (Submitted and Processing).
- Do not duplicate the visible question or its conversation history on retry.
- Verify three flows: a failed request, a successful retry, and the normal send flow.
- Link the pull request and this state diagram in issue #1.

## 5. Assumptions to confirm against the code

- State names match the RAG implementation in PR #7. Rename states here if the code uses different names (for example "Streaming").
- "Insufficient evidence" has no retry, because it is a valid result. Add a transition if the team decides otherwise.
- There is no final state; the chat returns to Idle after every request.
