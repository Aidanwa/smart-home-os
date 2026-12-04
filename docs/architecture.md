# Architecture

Everything runs on one Raspberry Pi. Outside callers reach only the gateway, over Tailscale HTTPS. The agent has no port of its own and acts on the house by calling the gateway's REST API as the user. Details per part: CLAUDE.md.

```mermaid
flowchart LR
    subgraph Phones["Phones and browsers"]
        UI["Web app / PWA<br/>(React SPA, cookie JWT)"]
        SC["iPhone Shortcuts<br/>(Siri, arrive/leave, Health; API token)"]
        CAL["iPhone Calendar<br/>(CalDAV, calendar password)"]
    end

    subgraph Pi["Raspberry Pi"]
        subgraph Compose["docker compose"]
            GW["gateway :8000<br/>API, SPA, auth, device control,<br/>scheduler, day curves, history,<br/>health, calendar, web push"]
            AG["agent :8001<br/>LLM loop + tools, Whisper"]
            PG[("postgres<br/>users, routines, curves,<br/>history, health")]
            RD[("redis<br/>digital twin, caches,<br/>push queue")]
            RAD[("radicale<br/>.ics per person")]
            SCALE["scale (profile)<br/>BLE → MQTT"]
        end
        MQ["Mosquitto :1884"]
        Z2M["Zigbee2MQTT"]
    end

    ZB["Zigbee devices"]
    BLE["Smart scale"]
    OAI["OpenAI"]
    SP["Spotify API"]
    WX["api.weather.gov"]
    PUSH["Web Push (Apple/Google)"]

    UI -- "HTTPS + WS" --> GW
    SC -- "Bearer shos_…" --> GW
    CAL -- "/dav" --> GW
    GW -- "proxy /api/agent, /internal/*" --> AG
    AG -- "REST as the user" --> GW
    AG -- "memory, secrets" --> PG
    GW --> PG
    GW --> RD
    GW -- "X-Remote-User (calendar_net)" --> RAD
    GW <-- "MQTT" --> MQ
    SCALE -- "health/scale/raw" --> MQ
    Z2M <-- "MQTT" --> MQ
    Z2M <-- "USB coordinator" --> ZB
    BLE -.-> SCALE
    AG --> OAI
    AG --> SP
    AG --> WX
    GW --> PUSH
```
