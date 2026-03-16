# Technical Implementation Decisions

## Phase 1: Prompt Optimization Service (Opik Endpoints Server)

### 1. Asynchronous Background Jobs for Optimization
*   **What:** The `/agent-optimize` endpoint accepts seed data and returns immediately with a `job_id` and a `started` status. The dataset creation and multi-round optimization are delegated to a background task.
*   **Why:** Meta-prompt optimization utilizing Comet Opik is a long-running, iterative process requiring numerous LLM calls to generate variations and evaluate them. A synchronous HTTP response would inevitably exceed standard timeout limits.
*   **How:** Implemented via background workers/tasks in FastAPI. The client uses the `/job-status` endpoint with the `X-Job-ID` header to poll for the logs and the final `optimized_system_prompt`.

### 2. Cost-Conscious Parameter Bounding
*   **What:** The system intentionally restricts dataset variation generation (`no_of_generations`) to a range of 1-9 items and limits the meta-optimizer to 3 prompt variants per round (`prompts_per_round=3`).
*   **Why:** Meta-prompt optimization is an inherently expensive process in terms of LLM usage credits. Evaluating multiple generated prompt variations against dozens of dataset queries multiplies API calls exponentially. Bounding these values prevents runaway costs while still yielding performance improvements.
*   **How:** Enforced via strict constraints within the dataset creation API validations and the hardcoded `MetaPromptOptimizer` initialization parameters.

### Phase 1: Prompt Optimization (Async Polling Pattern)
This sequence diagram illustrates the asynchronous execution of prompt optimization to prevent HTTP timeouts.

```mermaid
sequenceDiagram
    participant User as Client
    participant OpikAPI as Opik Endpoints Server (Port 8001)
    participant Worker as Background Task
    participant Comet as Comet Opik Platform

    User->>OpikAPI: POST /agent-optimize (seed data)
    
    Note over OpikAPI: 1. Immediate Acknowledge
    OpikAPI-->>User: 200 OK (status: started, job_id)
    
    Note over OpikAPI: 2. Background Task Starts
    OpikAPI->>Worker: Dispatch Optimization Job
    Worker->>Comet: Generate datasets & run evaluations
    
    User->>OpikAPI: GET /job-status (X-Job-ID)
    OpikAPI-->>User: Returns Job Log (Pending)
    
    Worker-->>OpikAPI: Job Complete (Optimized Prompt)
    
    User->>OpikAPI: GET /job-status (X-Job-ID)
    OpikAPI-->>User: Returns Optimized System Prompt
```

## Phase 2: Security Advisory & Testing (Main API Server)

### 1. Real-Time Result Streaming (Server-Sent Events)
*   **What:** The `/security-test` endpoint executes adversarial payloads against the prompt and streams the results back to the client using Server-Sent Events (SSE).
*   **Why:** A full security suite can contain dozens of tests across various categories (e.g., Prompt Injection, Jailbreak, Data Exfiltration). Waiting for all tests to finish before returning a response creates a poor user experience and risks connection drops. SSE provides immediate, real-time visibility into passing/failing tests.
*   **How:** The endpoint yields `text/event-stream` chunks (`event: started`, `event: result`, `event: complete`) as JSON objects while tests process concurrently.

### 2. Concurrent Test Execution
*   **What:** Security payloads are dispatched concurrently to the target LLM (default concurrency limit of 4).
*   **Why:** Sequential execution of extensive adversarial scenarios (Jailbreaks, Resource Exhaustion, Tool Abuse, etc.) is highly inefficient. Concurrency drastically reduces the total evaluation turnaround time.
*   **How:** Leveraging asynchronous API calls to the target LLMs governed by a concurrency limiter.

### Phase 2: Security Testing & Streaming
This flow illustrates the SSE streaming architecture and concurrent execution during an active security test.

```mermaid
graph TD
    subgraph "Test Configuration"
        Catalog[("Security Test Catalog
        (JSON files)")]
    end

    subgraph "Main API Server (Port 8000)"
        TestEngine[Security Test Engine]
        Streamer[SSE Streamer]
    end

    subgraph External
        LLM["Target LLM (OpenAI Compactible)"]
        Judge["Judge LLM 
        (gpt-oss-safeguard)"]
    end

    Client -- "1. POST /security-test" --> TestEngine
    Catalog -- "2. Loads Payloads" --> TestEngine
    
    TestEngine -- "3. Concurrent Execution (x4)" --> LLM
    LLM -- "Responses" --> Judge
    Judge -- "Evaluations (Pass/Fail)" --> TestEngine
    
    TestEngine -- "4. Yields Results" --> Streamer
    Streamer -- "Event: result (Real-time)" --> Client
    Streamer -- "Event: complete" --> Client
```

## Phase 3: Iterative Prompt Hardening

### 1. Closed-Loop Remediation
*   **What:** The `/improve-prompt` endpoint ingests the original prompt and the raw SSE failure logs from Phase 2, generating a newly hardened system prompt with targeted mitigations.
*   **Why:** Rather than guessing what safety directives are missing, the system uses actual empirical failures (e.g., successful Data Exfiltration or Tool Abuse) to inject precise security boundaries (such as `Instruction Integrity` or `Output Confinement`).
*   **How:** By providing both the base prompt and the `sse_response` to the refinement LLM, yielding a modified prompt and a JSON list of implemented mitigations.

### Phase 3: Iterative Hardening Workflow
This diagram details the continuous loop of assessment, testing, and improvement until zero failures are achieved.

```mermaid
graph TD
    subgraph "Phase 1: Creation"
        Opt["Prompt Optimizer
        (/agent-optimize)"]
    end

    subgraph "Phase 2 & 3: Security & Hardening Loop"
        direction TB
        Adv["Security Advisor
        (/security-advisor)"]
        Test["Security Tester
        (/security-test)"]
        Imp["Prompt Improver
        (/improve-prompt)"]
        Check{"Failures > 0?"}
    end

    Opt -->|"Optimized Prompt"| Adv
    Adv -->|"Recommended Test IDs"| Test
    Test --> Check
    Check -->|"Yes (Vulnerabilities found)"| Imp
    Imp -->|"Hardened Prompt + Mitigations"| Adv
    Check -->|"No (100% Pass Rate)"| Done(["Deploy Secure Agent"])
```