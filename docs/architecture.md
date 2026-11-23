# SigmaCurve architecture

Diagrams are Mermaid and render on GitHub. They describe the target design from
the research document (sections 3, 6, 9 and 10). Only `data`, `features` and
`state` are in scope for year 1.

## 1. System context: three logically separate systems

The Market Intelligence Engine must estimate the market without knowing the
trader's position. The Decision Engine is the only place where market view and
portfolio meet. The Hedging Engine runs only when the Decision Engine asks for
protection or restructuring.

```mermaid
flowchart LR
    MD[(Market data<br/>spot, futures, option chain,<br/>volume, OI, IV)]
    CM[(Contract master<br/>expiry, strike, lot, calendar)]

    subgraph MIE[Market Intelligence Engine]
        direction TB
        F[Feature pipeline<br/>trend, momentum, persistence,<br/>absorption, volatility, structure]
        S[Market state model<br/>P(state), P(transition),<br/>confidence]
        F --> S
    end

    subgraph TDE[Trading Decision Engine]
        direction TB
        D[Strategy selection<br/>sizing, constraints,<br/>no-trade allowed]
    end

    subgraph SCH[SigmaCurve Recursive Hedging Engine]
        direction TB
        C[Candidate generation]
        T[Hedge tree search<br/>beam, pruning, caching]
        U[Utility: E PnL minus lambda CVaR]
        C --> T --> U
    end

    P[(Portfolio<br/>positions, limits,<br/>objectives)]
    SC[Scenario engine<br/>joint spot, IV, skew,<br/>time, liquidity]
    PR[Pricing and Greeks]
    R[Recommendation<br/>+ rationale + approval]
    UI[User interface]

    MD --> F
    CM --> F
    S -->|market view only| D
    P --> D
    D -->|if protection useful| C
    P --> C
    SC --> U
    PR --> SC
    U --> R
    D --> R
    R --> UI
    UI -->|accept / reject recorded| R

    S -.->|never sees| P
```

## 2. Modular monolith: package dependency direction

One deployable application. Arrows point from a package to what it may import.
A package never imports from anything below it in the diagram.

```mermaid
flowchart TB
    api[api<br/>FastAPI recommendation service] --> hedging
    hedging[hedging<br/>candidates, tree, search, utility] --> scenarios
    hedging --> portfolio
    scenarios[scenarios<br/>joint scenario sets] --> pricing
    scenarios --> portfolio
    portfolio[portfolio<br/>positions, cash flows, limits] --> data
    pricing[pricing<br/>valuation, Greeks, surface] --> data
    state[state<br/>labels, state model, transitions] --> features
    features[features<br/>returns, trend, momentum,<br/>persistence, volatility, structure] --> data
    data[data<br/>ingestion, contract master, snapshots]

    classDef y1 fill:#dff5e1,stroke:#2e7d32,color:#000
    classDef later fill:#f4f4f4,stroke:#9e9e9e,color:#000
    class data,features,state y1
    class pricing,portfolio,scenarios,hedging,api later
```

Green: year 1. Grey: year 2 and later.

## 3. Market-state estimation pipeline (year 1)

```mermaid
flowchart LR
    raw[(Raw observations<br/>timestamped, source-identified,<br/>never overwritten)]
    clean[Cleaning and alignment<br/>missing quotes, stale prices,<br/>bad ticks, holidays,<br/>no look-ahead alignment]
    feat[Feature snapshot<br/>X_t = trend, momentum, absorption,<br/>volatility, structure, uncertainty<br/>+ lookbacks + calc version]
    lab[State labels<br/>built from history without<br/>future information]
    base[Baseline models<br/>simple rules first]
    model[State model<br/>P(S_t = j given X_1..X_t)<br/>P(S_t+1 = j given S_t = i, X_t)]
    cal[Calibration and confidence<br/>Brier, log loss, reliability,<br/>model disagreement, regime novelty]
    out[Model output<br/>state probabilities, transitions,<br/>confidence, reasons, version]

    raw --> clean --> feat
    feat --> base
    feat --> model
    lab --> base
    lab --> model
    base -->|must be beaten| model
    model --> cal --> out
```

Gate to year 2: features are causal, stable, documented and add value beyond
the simple baselines.

## 4. State transitions under study

Four operational states from the research document, with the finer
weakening / consolidation / resumption structure from the week-1 learning log.
Whether "transitioning" stays one state or splits is open question SC-Q-15.

```mermaid
stateDiagram-v2
    [*] --> RangeBound
    RangeBound --> Bullish: acceptance above range
    RangeBound --> Bearish: acceptance below range
    Bullish --> Transitioning: trend weakening<br/>(decay evidence)
    Bearish --> Transitioning: trend weakening
    Transitioning --> Bullish: resumption
    Transitioning --> Bearish: reversal / resumption
    Transitioning --> RangeBound: consolidation persists
    Bullish --> Bullish: persistence
    Bearish --> Bearish: persistence
    RangeBound --> RangeBound: rotation
```

Each arrow is a transition probability to be estimated and calibrated, not a
rule.

## 5. Hedge tree (year 2)

The tree explains why positions were proposed. Portfolio accounting counts each
position exactly once regardless of how many tree relationships it has.

```mermaid
flowchart TB
    root["Root: existing position<br/>e.g. long NIFTY call"]
    none["No hedge<br/>(always a candidate)"]
    h1["Sell higher-strike call<br/>same expiry"]
    h2["Buy put spread"]
    h3["Reduce quantity"]
    h4["Different-expiry call<br/>(diagonal)"]
    h1a["Response to new<br/>short-call exposure"]
    h2a["Response to new<br/>vega / theta exposure"]

    root --> none
    root --> h1
    root --> h2
    root --> h3
    root --> h4
    h1 --> h1a
    h2 --> h2a

    eval["Each node: instrument, quantity, purpose,<br/>entry assumptions, exit conditions,<br/>dU = U(P+H) - U(P), status"]
    eval -.- h1
```

Search controls: configurable depth and branching, beam search, branch and
bound, dominance pruning, deduplication, caching. Naive growth is b^d.

## 6. Data model

```mermaid
erDiagram
    INSTRUMENT ||--o{ POSITION : "is held as"
    INSTRUMENT ||--o{ MARKET_SNAPSHOT : "quoted in"
    PORTFOLIO ||--o{ POSITION : contains
    POSITION ||--o{ HEDGE_RELATIONSHIP : "parent of"
    POSITION ||--o{ HEDGE_RELATIONSHIP : "child of"
    MARKET_SNAPSHOT ||--o{ FEATURE_SNAPSHOT : "derived into"
    FEATURE_SNAPSHOT ||--o{ MODEL_OUTPUT : "scored as"
    PORTFOLIO ||--o{ SIMULATION : "snapshot for"
    MODEL_OUTPUT ||--o{ SIMULATION : informs
    SIMULATION ||--o{ RECOMMENDATION : produces

    INSTRUMENT {
        string symbol
        string type
        float strike
        date expiry
        int lot_size
        string status
        int version
    }
    POSITION {
        uuid position_id
        uuid portfolio_id
        int signed_quantity
        float entry_price
        datetime entry_time
        float fees
        string lifecycle_status
    }
    HEDGE_RELATIONSHIP {
        uuid parent_node
        uuid child_position
        string hedge_reason
        string status
    }
    MARKET_SNAPSHOT {
        datetime ts
        string source
        float bid
        float ask
        float last
        int volume
        int open_interest
        float implied_vol
    }
    FEATURE_SNAPSHOT {
        datetime ts
        json feature_values
        json lookbacks
        string data_version
        string calc_version
    }
    MODEL_OUTPUT {
        datetime ts
        json state_probabilities
        json transition_estimates
        string calibration_version
        json confidence_diagnostics
    }
    SIMULATION {
        uuid simulation_id
        json portfolio_snapshot
        json scenario_set
        json assumptions
        string model_version
        string code_version
        int seed
        json cost_model
    }
    RECOMMENDATION {
        uuid recommendation_id
        string proposed_action
        string rationale
        float expected_benefit
        json risk_changes
        json constraints
        string approval_decision
    }
```

Every simulation must be replayable from its stored snapshot, scenario set,
assumptions, versions and seed.

## 7. Three-year roadmap

```mermaid
gantt
    title SigmaCurve research roadmap (evidence-gated, not calendar-gated)
    dateFormat  YYYY-MM
    axisFormat  %Y-%m
    section Year 1: Foundations
    Data quality and contract master        :y1a, 2026-11, 4M
    Feature definitions and tests           :y1b, 2026-12, 6M
    State labels and baselines              :y1c, 2027-03, 5M
    Statistical testing, gate review        :milestone, g1, 2027-10, 0d
    section Year 2: Decision and hedging
    Pricing, Greeks, portfolio accounting   :y2a, 2027-11, 5M
    Scenario engine and strategy comparison :y2b, 2028-02, 5M
    Recursive hedge search, CVaR, costs     :y2c, 2028-05, 5M
    Out-of-sample and stress gate           :milestone, g2, 2028-10, 0d
    section Year 3: Validation
    Walk-forward and paper trading          :y3a, 2028-11, 6M
    Live monitoring, drift, risk controls   :y3b, 2029-03, 6M
    Governance criteria met                 :milestone, g3, 2029-10, 0d
```

## 8. Expert feedback loop (how research changes land)

```mermaid
sequenceDiagram
    participant R as Researcher
    participant N as Notion hub
    participant E as Subject matter expert
    participant S as Slack
    participant G as GitHub repo

    R->>N: Add hypothesis / feature definition
    R->>N: Create Review Request with 2-3 questions
    N-->>S: Automation posts to #review-queue
    E->>N: Inline comments, suggested edits
    E->>N: Status = Reviewed, verdict
    N-->>S: Verdict posted to #sigmacurve-research
    alt Needs discussion
        E->>S: Thread discussion
        R->>N: Decision Record
        R->>G: docs/decisions/NNNN-*.md
    end
    R->>G: Tests first, then feature code, experiment record
    G-->>N: Experiment result linked from hypothesis
```
