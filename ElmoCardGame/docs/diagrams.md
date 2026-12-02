# Diagrams (Mermaid)

Same content as the TikZ figures for the paper (`docs/state_machine.tex`,
`docs/sequence_diagram.tex`, standalone, single ACM column ~8.5 cm). GitLab/GitHub render
Mermaid directly in Markdown.

## State machine of one session

```mermaid
stateDiagram-v2
    [*] --> Idle
    Idle --> Intro: start (participant ID -> condition)
    Intro --> Round: r = 1
    state Round {
        [*] --> Suggest
        Suggest --> Locked: head at card X, play suggestion
        Locked --> AwaitTap: t >= d_wav + latency + margin (unlock)
        AwaitTap --> Acknowledge: first valid tap (later taps ignored)
        Acknowledge --> Reveal: nod done
        Reveal --> ScoreUpdate: reaction done
        ScoreUpdate --> [*]
    }
    Round --> Round: r < 10, r++
    Round --> Closing: r = 10
    Closing --> End
    End --> [*]
    Round --> Paused: pause (cards locked)
    Paused --> Round: resume
    Round --> Aborted: end session
    Paused --> Aborted: end session
    Aborted --> End: partial CSV row written
```

## Sequence diagram of one round

```mermaid
sequenceDiagram
    participant I as iPad (Safari)
    participant S as Server
    participant E as ELMO
    participant L as Logger
    S->>L: round_start
    S->>E: set_pan / set_tilt (card X)
    S->>E: play_sound(suggestion WAV)
    I->>S: GET /api/state (polled every 150 ms)
    S-->>I: cards locked
    Note over S: wait d_wav + latency + margin
    S->>E: set_pan / set_tilt (participant)
    S->>L: unlock_ts
    I->>S: GET /api/state
    S-->>I: cards unlocked
    Note over I: participant taps card C
    I->>S: POST /api/tap (card C, client decision ms)
    S->>L: tap_ts, decision time, followed_robot
    S->>E: set_tilt down / up (nod)
    alt ELMO was right
        S->>E: set_screen(happy eyes) + play_sound(right reaction)
    else ELMO was wrong
        S->>E: set_screen(sad eyes) + play_sound(wrong reaction)
    end
    I->>S: GET /api/state
    S-->>I: reveal: heart at Y, "The right card was card number Y!"
    S->>L: CSV row (score_after)
    I->>S: GET /api/state
    S-->>I: "Hearts found: n/10"
```
