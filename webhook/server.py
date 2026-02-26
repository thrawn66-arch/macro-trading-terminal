# ============================================================
# webhook/server.py — FastAPI TradingView Webhook Receiver
# ============================================================
# Runs as a SEPARATE process from the Streamlit dashboard.
#
# START THE SERVER:
#   uvicorn webhook.server:app --host 0.0.0.0 --port 8000 --reload
#
# ── How to connect TradingView to this webhook: ───────────────
#   1. Create an alert on any TradingView chart
#   2. Under "Notifications", enable "Webhook URL"
#   3. Enter:  http://YOUR_PUBLIC_IP:8000/webhook/tradingview
#      (Use ngrok for localhost testing: ngrok http 8000)
#   4. In the "Message" field, paste this JSON template:
#
#   {
#     "ticker":        "{{ticker}}",
#     "exchange":      "{{exchange}}",
#     "interval":      "{{interval}}",
#     "price":          {{close}},
#     "volume":         {{volume}},
#     "action":        "BUY",
#     "strategy_name": "My Strategy Name",
#     "message":       "{{strategy.order.comment}}"
#   }
#
# ── Endpoints: ────────────────────────────────────────────────
#   POST /webhook/tradingview  →  Receive alert
#   GET  /alerts               →  View all received alerts
#   GET  /alerts/latest        →  Get most recent alert
#   GET  /health               →  Health check
#   DELETE /alerts             →  Clear alert log
# ============================================================

import json
import logging
import hmac
import hashlib
from datetime import datetime
from typing import Optional, List, Any, Dict

from fastapi import FastAPI, Request, HTTPException, BackgroundTasks, Header
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

# Load webhook secret from config
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from config.settings import WEBHOOK_SECRET

logging.basicConfig(
    level   = logging.INFO,
    format  = "%(asctime)s | %(levelname)s | %(message)s",
    datefmt = "%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("webhook")


# ── FastAPI App ───────────────────────────────────────────────────────────────

app = FastAPI(
    title       = "TradingView Webhook Receiver",
    description = "Receives TradingView chart alerts and makes them available to the dashboard",
    version     = "1.0.0",
    docs_url    = "/docs",    # Swagger UI: http://localhost:8000/docs
    redoc_url   = "/redoc",
)

# Allow cross-origin requests (needed if Streamlit calls this API)
# NOTE: allow_credentials=True is incompatible with allow_origins=["*"].
# Browsers reject credentialed requests to wildcard origins per the CORS spec.
app.add_middleware(
    CORSMiddleware,
    allow_origins     = ["*"],
    allow_credentials = False,
    allow_methods     = ["*"],
    allow_headers     = ["*"],
)

# ── In-memory Alert Store ─────────────────────────────────────────────────────
# Replace with a database (SQLite/PostgreSQL) for production deployments
_alert_store: List[Dict[str, Any]] = []


# ── Pydantic Models ───────────────────────────────────────────────────────────

class TradingViewAlert(BaseModel):
    """
    Expected JSON structure from a TradingView webhook alert.

    In your TradingView alert message box, use this template:
    ─────────────────────────────────────────────────────────
    {
      "ticker":        "{{ticker}}",
      "exchange":      "{{exchange}}",
      "interval":      "{{interval}}",
      "price":          {{close}},
      "volume":         {{volume}},
      "action":        "BUY",
      "strategy_name": "MyStrategy",
      "message":       "{{strategy.order.comment}}"
    }
    ─────────────────────────────────────────────────────────
    TradingView fills in {{placeholders}} automatically.
    """
    ticker:        str             = Field(...,   description="Asset ticker, e.g. BTCUSDT")
    exchange:      Optional[str]   = Field("N/A", description="Exchange, e.g. BINANCE")
    interval:      Optional[str]   = Field("1D",  description="Chart timeframe, e.g. 1H")
    price:         Optional[float] = Field(0.0,   description="Closing price at alert time")
    volume:        Optional[float] = Field(0.0,   description="Volume at alert time")
    action:        Optional[str]   = Field("NEUTRAL", description="BUY | SELL | NEUTRAL")
    strategy_name: Optional[str]   = Field("Manual Alert", description="Alert/strategy name")
    message:       Optional[str]   = Field("",    description="Custom message or comment")
    timestamp:     Optional[str]   = Field(None,  description="ISO timestamp (auto-set if empty)")


class AlertResponse(BaseModel):
    status:    str
    alert_id:  int
    ticker:    str
    action:    str
    price:     float
    timestamp: str


# ── Routes ────────────────────────────────────────────────────────────────────

@app.get("/", tags=["Info"])
async def root():
    """Dashboard: lists all available endpoints."""
    return {
        "service": "TradingView Webhook Receiver",
        "status":  "online",
        "docs":    "http://localhost:8000/docs",
        "endpoints": {
            "POST /webhook/tradingview": "Receive a TradingView alert",
            "GET  /alerts":             "View all stored alerts (newest first)",
            "GET  /alerts/latest":      "Get the most recent alert",
            "GET  /health":             "Health check",
            "DELETE /alerts":           "Clear all stored alerts",
        },
    }


@app.post(
    "/webhook/tradingview",
    response_model = AlertResponse,
    tags           = ["Webhook"],
    summary        = "Receive a TradingView alert",
)
async def receive_tradingview_alert(
    request:          Request,
    background_tasks: BackgroundTasks,
    x_signature:      Optional[str] = Header(None),  # Optional HMAC verification
):
    """
    Main webhook endpoint.

    Handles two payload formats:
    - application/json  →  Parsed directly as TradingViewAlert
    - text/plain        →  Attempts JSON parse; falls back to raw message storage

    Optional security: If X-Signature header is present, verifies HMAC-SHA256
    using the WEBHOOK_SECRET from your .env file.
    """
    content_type = request.headers.get("content-type", "")
    raw_body     = await request.body()

    # ── Optional HMAC Signature Verification ─────────────────────────────────
    if x_signature and WEBHOOK_SECRET:
        expected_sig = hmac.new(
            WEBHOOK_SECRET.encode(), raw_body, hashlib.sha256
        ).hexdigest()
        if not hmac.compare_digest(x_signature, f"sha256={expected_sig}"):
            logger.warning("Webhook signature verification FAILED — possible spoofing attempt")
            raise HTTPException(status_code=401, detail="Invalid webhook signature")

    # ── Parse Payload ─────────────────────────────────────────────────────────
    try:
        if "application/json" in content_type:
            payload = await request.json()
        else:
            # TradingView sometimes sends text/plain — try to parse as JSON
            raw_text = raw_body.decode("utf-8").strip()
            try:
                payload = json.loads(raw_text)
            except json.JSONDecodeError:
                # Graceful fallback: store as raw message
                payload = {"ticker": "UNKNOWN", "message": raw_text, "action": "ALERT"}
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Malformed payload: {e}")

    # ── Enrich & Store ────────────────────────────────────────────────────────
    payload["received_at"] = datetime.now().isoformat()
    payload["alert_id"]    = len(_alert_store) + 1

    # Ensure required fields have defaults
    payload.setdefault("ticker",        "UNKNOWN")
    payload.setdefault("action",        "NEUTRAL")
    payload.setdefault("price",         0.0)
    payload.setdefault("strategy_name", "Manual Alert")
    payload.setdefault("message",       "")

    _alert_store.append(payload)

    logger.info(
        f"📨 Alert #{payload['alert_id']} | "
        f"{payload['ticker']} | "
        f"{payload['action']} @ {payload['price']} | "
        f"{payload.get('strategy_name','')}"
    )

    # ── Background Processing ──────────────────────────────────────────────────
    background_tasks.add_task(_process_alert, payload)

    return AlertResponse(
        status    = "received",
        alert_id  = payload["alert_id"],
        ticker    = payload["ticker"],
        action    = payload["action"],
        price     = float(payload.get("price", 0.0)),
        timestamp = payload["received_at"],
    )


@app.get("/alerts", tags=["Alerts"])
async def get_all_alerts(limit: int = 100):
    """Return the N most recent alerts, newest first."""
    return {
        "total_received": len(_alert_store),
        "returned":       min(limit, len(_alert_store)),
        "alerts":         list(reversed(_alert_store[-limit:])),
    }


@app.get("/alerts/latest", tags=["Alerts"])
async def get_latest_alert():
    """Return the single most recent alert (useful for polling from Streamlit)."""
    if not _alert_store:
        return JSONResponse(
            status_code = 200,
            content     = {"message": "No alerts received yet", "alert": None},
        )
    return {"alert": _alert_store[-1]}


@app.get("/alerts/{alert_id}", tags=["Alerts"])
async def get_alert_by_id(alert_id: int):
    """Return a specific alert by its sequential ID."""
    alert = next((a for a in _alert_store if a.get("alert_id") == alert_id), None)
    if not alert:
        raise HTTPException(status_code=404, detail=f"Alert #{alert_id} not found")
    return alert


@app.delete("/alerts", tags=["Alerts"])
async def clear_alerts():
    """Clear all stored alerts from memory."""
    count = len(_alert_store)
    _alert_store.clear()
    logger.info(f"Alert store cleared ({count} alerts removed)")
    return {"status": "cleared", "alerts_removed": count}


@app.get("/health", tags=["Info"])
async def health_check():
    return {
        "status":          "healthy",
        "alerts_received": len(_alert_store),
        "uptime_info":     "Server is running",
    }


# ── Background Alert Processor ────────────────────────────────────────────────

async def _process_alert(alert: dict) -> None:
    """
    Extend this function to add real automation:

    ── Notification Examples: ───────────────────────────────────
    # Telegram:
    #   import httpx
    #   url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    #   await httpx.AsyncClient().post(url, json={
    #       "chat_id": CHAT_ID,
    #       "text": f"🚨 {alert['ticker']} {alert['action']} @ {alert['price']}"
    #   })

    ── Trade Execution Examples: ────────────────────────────────
    # MetaTrader 5 (via MT5 Python bridge):
    #   if alert['action'] == 'BUY':
    #       mt5.order_send({...})

    # Interactive Brokers (via ib_insync):
    #   if alert['action'] == 'SELL':
    #       ib.placeOrder(contract, MarketOrder('SELL', 1))

    ── Database Logging: ────────────────────────────────────────
    # SQLite (simple):
    #   conn.execute("INSERT INTO alerts VALUES (?,?,?,?)",
    #       (alert['ticker'], alert['action'], alert['price'], alert['received_at']))

    ── Discord Webhook: ─────────────────────────────────────────
    # import httpx
    # await httpx.AsyncClient().post(DISCORD_WEBHOOK_URL, json={
    #     "content": f"**{alert['ticker']}** — {alert['action']} @ {alert['price']}"
    # })
    """
    ticker = alert.get("ticker", "")
    action = alert.get("action", "NEUTRAL")
    price  = alert.get("price", 0.0)

    logger.info(f"  → Processing: {ticker} {action} @ {price}")

    # ── Add your notification / trade logic here ──────────────────────────────


# ── Entry Point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import uvicorn
    print("\n" + "="*60)
    print("  TradingView Webhook Server")
    print("  URL:  http://localhost:8000")
    print("  Docs: http://localhost:8000/docs")
    print("="*60 + "\n")
    uvicorn.run("webhook.server:app", host="0.0.0.0", port=8000, reload=True)
