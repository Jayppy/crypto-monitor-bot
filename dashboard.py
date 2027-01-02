"""Local-only premium dashboard for the Kraken monitor and guarded trading engine."""
from __future__ import annotations

import json
import os
import hmac
import threading
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, jsonify, request

from live_trader import state_file_lock
from dashboard_controls import apply_control

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.getenv("DATA_DIR", str(BASE_DIR))).expanduser()
LIVE_STATE_FILE = DATA_DIR / "live_trading_state.json"
PAPER_STATE_FILE = DATA_DIR / "paper_portfolio.json"
HISTORY_FILE = DATA_DIR / "market_history.json"
SYMBOLS = ("BTC/USD", "QNT/USD")

app = Flask(__name__)
_balance_cache = {"time": 0.0, "payload": None}
_balance_lock = threading.Lock()

HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="theme-color" content="#080d19">
<title>Northstar | Crypto Trading Terminal</title>
<style>
:root{color-scheme:dark;--bg:#080d19;--panel:#101827;--panel2:#121e30;--line:#24334a;--muted:#8392aa;--text:#e9f0fb;--cyan:#5ce1e6;--blue:#6c8cff;--green:#3ad6a0;--red:#ff6d84;--amber:#f3c56a;--shadow:0 18px 60px rgba(0,0,0,.28)}
*{box-sizing:border-box}html{scroll-behavior:smooth}body{margin:0;background:radial-gradient(1000px 550px at 82% -10%,rgba(60,113,190,.18),transparent 68%),radial-gradient(700px 450px at -15% 15%,rgba(28,180,180,.10),transparent 65%),var(--bg);color:var(--text);font:14px/1.5 Inter,ui-sans-serif,system-ui,-apple-system,Segoe UI,Roboto,Arial,sans-serif;min-height:100vh}
button{font:inherit;color:inherit} .shell{display:grid;grid-template-columns:248px minmax(0,1fr);min-height:100vh}.sidebar{position:sticky;top:0;height:100vh;padding:26px 18px;border-right:1px solid rgba(130,155,190,.15);background:rgba(9,15,27,.72);backdrop-filter:blur(18px);display:flex;flex-direction:column;z-index:5}.brand{display:flex;align-items:center;gap:12px;padding:0 10px 28px}.brand-mark{width:39px;height:39px;border-radius:13px;background:linear-gradient(135deg,#64e6dc,#5a84ff);display:grid;place-items:center;box-shadow:0 10px 26px rgba(80,164,235,.23)}.brand-mark svg{width:23px;height:23px}.brand-name{font-size:16px;font-weight:780;letter-spacing:.12em}.brand-sub{font-size:10px;color:var(--muted);letter-spacing:.17em;text-transform:uppercase;margin-top:1px}.nav-label{font-size:10px;color:#65758f;font-weight:750;letter-spacing:.16em;padding:12px 12px 8px;text-transform:uppercase}.nav a{display:flex;align-items:center;gap:12px;padding:11px 12px;border-radius:11px;color:#98a8c0;text-decoration:none;margin:3px 0;transition:.2s}.nav a.active,.nav a:hover{background:linear-gradient(100deg,rgba(92,225,230,.12),rgba(108,140,255,.08));color:#f0f7ff}.nav svg{width:17px;height:17px;opacity:.9}.sidebar-bottom{margin-top:auto}.connection-card{padding:14px;border:1px solid var(--line);border-radius:14px;background:linear-gradient(145deg,rgba(25,43,63,.85),rgba(14,24,39,.8))}.connection-head{display:flex;align-items:center;gap:8px;font-size:12px;font-weight:700}.dot{width:7px;height:7px;border-radius:50%;background:var(--amber);box-shadow:0 0 0 4px rgba(243,197,106,.1)}.dot.ok{background:var(--green);box-shadow:0 0 0 4px rgba(58,214,160,.1)}.connection-copy{color:var(--muted);font-size:11px;margin-top:8px}
main{min-width:0;padding:27px clamp(18px,3vw,46px) 40px;max-width:1700px;width:100%;margin:0 auto}.topbar{display:flex;justify-content:space-between;align-items:center;gap:18px;margin-bottom:28px}.eyebrow{font-size:10px;color:var(--cyan);letter-spacing:.2em;text-transform:uppercase;font-weight:800}.page-title{font-size:27px;letter-spacing:-.04em;line-height:1.15;margin:5px 0 4px;font-weight:780}.subline{font-size:12px;color:var(--muted)}.top-actions{display:flex;align-items:center;gap:12px}.live-pill{border:1px solid rgba(243,197,106,.25);background:rgba(243,197,106,.08);color:var(--amber);border-radius:999px;padding:8px 12px;font-size:11px;font-weight:750;display:flex;gap:8px;align-items:center;white-space:nowrap}.live-pill .dot{width:6px;height:6px}.icon-btn{height:37px;width:37px;display:grid;place-items:center;border-radius:11px;border:1px solid var(--line);background:#101a2b;color:#a9b8ce;cursor:pointer}.icon-btn svg{width:16px;height:16px}
.grid{display:grid;gap:15px}.metrics{grid-template-columns:repeat(4,minmax(0,1fr));margin-bottom:15px}.card{background:linear-gradient(155deg,rgba(20,32,50,.94),rgba(13,22,36,.94));border:1px solid rgba(125,155,192,.15);border-radius:17px;box-shadow:var(--shadow);min-width:0}.metric{padding:18px 19px;position:relative;overflow:hidden}.metric:after{content:"";position:absolute;width:105px;height:105px;border-radius:50%;right:-42px;top:-48px;background:radial-gradient(circle,rgba(93,224,225,.10),transparent 70%)}.metric-top{display:flex;align-items:center;justify-content:space-between;color:#8d9db5;font-size:11px;font-weight:650}.metric-icon{height:29px;width:29px;border-radius:9px;display:grid;place-items:center;background:rgba(92,225,230,.09);color:var(--cyan)}.metric-icon svg{width:15px;height:15px}.metric-value{font-size:26px;letter-spacing:-.045em;font-weight:760;margin:13px 0 2px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.metric-foot{font-size:11px;color:var(--muted)}.accent-green{color:var(--green)}.accent-red{color:var(--red)}.accent-amber{color:var(--amber)}
.content-grid{grid-template-columns:minmax(0,1.7fr) minmax(290px,.9fr);align-items:stretch;margin-bottom:15px}.card-head{display:flex;justify-content:space-between;align-items:flex-start;gap:12px;padding:19px 20px 0}.card-title{font-size:13px;font-weight:760;letter-spacing:-.01em}.card-desc{font-size:11px;color:var(--muted);margin-top:3px}.chart-wrap{padding:12px 15px 15px}.chart-toolbar{display:flex;align-items:center;gap:6px}.chart-tab{border:1px solid transparent;border-radius:8px;background:transparent;color:#8494ae;padding:6px 9px;font-size:10px;font-weight:700;cursor:pointer}.chart-tab.active{border-color:rgba(92,225,230,.2);background:rgba(92,225,230,.09);color:var(--cyan)}.chart-stat{padding:0 5px 0 6px;margin:6px 0 0 5px}.chart-price{font-size:22px;font-weight:760;letter-spacing:-.04em}.chart-change{font-size:10px;color:var(--muted);margin-left:9px}.canvas-box{height:245px;position:relative;margin-top:8px}.canvas-box canvas{height:100%;width:100%;display:block}.chart-legend{display:flex;gap:17px;color:var(--muted);font-size:10px;padding:4px 7px}.legend-dot{display:inline-block;width:6px;height:6px;border-radius:50%;margin-right:6px;background:var(--cyan)}
.side-stack{display:grid;grid-template-rows:1fr 1fr;gap:15px}.safety-body{padding:17px 20px 20px}.safety-banner{display:flex;gap:12px;align-items:flex-start;border:1px solid rgba(243,197,106,.2);background:rgba(243,197,106,.06);border-radius:12px;padding:12px}.shield{height:33px;width:33px;border-radius:10px;background:rgba(243,197,106,.12);color:var(--amber);display:grid;place-items:center;flex:0 0 auto}.shield svg{width:18px;height:18px}.safety-title{font-size:12px;font-weight:760}.safety-copy{font-size:10px;color:#a1afc2;margin-top:3px}.safety-stats{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-top:13px}.safety-stat{background:rgba(255,255,255,.025);border:1px solid rgba(125,155,192,.11);padding:10px;border-radius:10px}.safety-stat label{font-size:10px;color:var(--muted);display:block}.safety-stat strong{font-size:13px;display:block;margin-top:3px}.control-body{padding:15px 20px 19px}.control-note{font-size:10px;color:var(--muted);margin:0 0 12px}.control-buttons{display:grid;grid-template-columns:1fr 1fr;gap:8px}.control-btn{padding:9px 10px;border-radius:9px;border:1px solid var(--line);background:#17243a;color:#c9d5e7;font-size:10px;font-weight:750;cursor:pointer;transition:.2s}.control-btn:hover{border-color:#52749e;transform:translateY(-1px)}.control-btn.primary{background:linear-gradient(110deg,#287b87,#365fc2);border-color:transparent;color:white}.control-btn.danger{border-color:rgba(255,109,132,.3);background:rgba(255,109,132,.08);color:#ff9aaa}.control-message{font-size:10px;color:var(--muted);min-height:15px;margin-top:10px}
.lower-grid{grid-template-columns:minmax(0,1.22fr) minmax(0,1fr);margin-bottom:15px}.table-wrap{padding:12px 18px 18px;overflow-x:auto}table{border-collapse:collapse;width:100%;white-space:nowrap}th{text-align:left;font-size:9px;letter-spacing:.1em;text-transform:uppercase;color:#7587a1;font-weight:760;padding:9px 9px;border-bottom:1px solid rgba(125,155,192,.15)}td{padding:11px 9px;border-bottom:1px solid rgba(125,155,192,.08);font-size:11px;color:#c7d3e5}tbody tr:last-child td{border-bottom:0}.asset-cell{display:flex;align-items:center;gap:9px;font-weight:720}.coin{width:25px;height:25px;border-radius:8px;display:grid;place-items:center;font-size:9px;font-weight:800;background:rgba(92,225,230,.1);color:var(--cyan)}.coin.qnt{background:rgba(108,140,255,.12);color:#9dadff}.tag{display:inline-flex;padding:4px 7px;border-radius:6px;font-size:9px;font-weight:750;background:rgba(58,214,160,.09);color:var(--green)}.tag.bear{background:rgba(255,109,132,.09);color:var(--red)}.tag.neutral{background:rgba(243,197,106,.09);color:var(--amber)}.allocation{padding:17px 20px 20px}.allocation-summary{display:flex;justify-content:space-between;align-items:center;margin-bottom:14px}.allocation-total{font-size:22px;font-weight:760;letter-spacing:-.04em}.allocation-label{font-size:10px;color:var(--muted)}.allocation-row{margin:13px 0}.allocation-meta{display:flex;justify-content:space-between;font-size:10px;margin-bottom:7px;color:#b7c5d8}.bar{height:7px;background:#1d2b40;border-radius:99px;overflow:hidden}.bar span{height:100%;display:block;border-radius:99px;background:linear-gradient(90deg,#59deda,#6c8cff)}.bar.qnt span{background:linear-gradient(90deg,#788bff,#b18cff)}.bar.cash span{background:linear-gradient(90deg,#3ad6a0,#8bdba4)}
.activity{margin-bottom:15px}.activity-list{padding:11px 20px 17px}.activity-item{display:grid;grid-template-columns:30px minmax(0,1fr) auto;gap:10px;align-items:center;padding:10px 0;border-bottom:1px solid rgba(125,155,192,.08)}.activity-item:last-child{border:0}.activity-icon{height:29px;width:29px;border-radius:9px;display:grid;place-items:center;background:rgba(92,225,230,.08);color:var(--cyan);font-size:12px;font-weight:800}.activity-icon.sell{background:rgba(255,109,132,.08);color:var(--red)}.activity-main{font-size:11px;font-weight:680}.activity-sub{font-size:10px;color:var(--muted);margin-top:2px}.activity-value{text-align:right;font-size:11px;font-weight:750}.empty{padding:20px;text-align:center;color:var(--muted);font-size:11px}.footer{display:flex;justify-content:space-between;gap:12px;color:#63738c;font-size:10px;padding:8px 3px}.mobile-menu{display:none}
@media(max-width:1120px){.shell{grid-template-columns:205px minmax(0,1fr)}.metrics{grid-template-columns:repeat(2,minmax(0,1fr))}.content-grid{grid-template-columns:minmax(0,1.4fr) minmax(260px,.9fr)}}
@media(max-width:850px){.shell{grid-template-columns:1fr}.sidebar{position:relative;height:auto;padding:13px 17px;border-right:0;border-bottom:1px solid rgba(130,155,190,.15);display:block}.brand{padding:0}.nav,.nav-label,.sidebar-bottom{display:none}.mobile-menu{display:block}.topbar{margin-bottom:20px}.content-grid,.lower-grid{grid-template-columns:1fr}.side-stack{grid-template-columns:1fr 1fr;grid-template-rows:auto}.side-stack>.card{min-height:190px}}
@media(max-width:580px){main{padding:19px 13px 28px}.page-title{font-size:23px}.top-actions{gap:7px}.live-pill{font-size:9px;padding:7px 9px}.metrics{gap:9px}.metric{padding:14px}.metric-value{font-size:21px}.metric-top{font-size:9px}.card-head{padding:16px 15px 0}.chart-wrap{padding:10px 9px 12px}.canvas-box{height:205px}.side-stack{grid-template-columns:1fr;grid-template-rows:auto}.control-buttons{grid-template-columns:1fr 1fr}.table-wrap{padding:10px 11px 14px}.allocation{padding:15px}.footer{flex-direction:column}.subline{max-width:240px}}
</style>
</head>
<body>
<div class="shell">
  <aside class="sidebar">
    <div class="brand">
      <div class="brand-mark"><svg viewBox="0 0 24 24" fill="none" stroke="#07121e" stroke-width="2.3" stroke-linecap="round" stroke-linejoin="round"><path d="M4 17.5 9.2 6l3.1 7.2L16 5l4 12.5"/><path d="M3 20h18"/></svg></div>
      <div><div class="brand-name">NORTHSTAR</div><div class="brand-sub">Trading intelligence</div></div>
    </div>
    <div class="nav-label">Workspace</div>
    <nav class="nav">
      <a class="active" href="#overview"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><rect x="3" y="3" width="8" height="8" rx="2"/><rect x="13" y="3" width="8" height="5" rx="2"/><rect x="13" y="10" width="8" height="11" rx="2"/><rect x="3" y="13" width="8" height="8" rx="2"/></svg>Overview</a>
      <a href="#markets"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M3 18 9 11l4 4 8-10"/><path d="M15 5h6v6"/></svg>Markets</a>
      <a href="#portfolio"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><rect x="3" y="5" width="18" height="14" rx="3"/><path d="M3 10h18M7 15h4"/></svg>Portfolio</a>
      <a href="#activity"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M5 4h14v16H5zM8 8h8M8 12h8M8 16h5"/></svg>Activity</a>
    </nav>
    <div class="nav-label" style="margin-top:22px">System</div>
    <nav class="nav"><a href="#safety"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M12 3 20 6v5c0 5-3.5 8.5-8 10-4.5-1.5-8-5-8-10V6z"/><path d="m9 12 2 2 4-4"/></svg>Safety center</a></nav>
    <div class="sidebar-bottom">
      <div class="connection-card"><div class="connection-head"><span class="dot" id="sideDot"></span><span id="sideConnection">Checking Kraken</span></div><div class="connection-copy" id="sideCopy">Private account connection status</div></div>
      <div class="connection-copy" style="padding:15px 5px 0">NORTHSTAR TERMINAL · SECURE REMOTE SESSION</div>
    </div>
  </aside>
  <main id="overview">
    <div class="topbar">
      <div><div class="eyebrow">Command overview / Kraken spot</div><h1 class="page-title">Trading dashboard</h1><div class="subline">Your market, portfolio and execution safety at a glance.</div></div>
      <div class="top-actions"><div class="live-pill"><span class="dot"></span><span id="modePill">LIVE EXECUTION LOCKED</span></div><button class="icon-btn" id="refreshBtn" title="Refresh data"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M20 7v5h-5M4 17v-5h5"/><path d="M5.6 9A7 7 0 0 1 18 6l2 6M4 12l2 6a7 7 0 0 0 12.4-3"/></svg></button></div>
    </div>

    <section class="grid metrics">
      <div class="card metric"><div class="metric-top"><span>PAPER PORTFOLIO VALUE</span><span class="metric-icon"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M3 7h18M5 4h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2Z"/><path d="M16 14h2"/></svg></span></div><div class="metric-value" id="paperEquity">—</div><div class="metric-foot" id="paperPnl">Simulation account · awaiting data</div></div>
      <div class="card metric"><div class="metric-top"><span>KRAKEN AVAILABLE USD</span><span class="metric-icon"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><circle cx="12" cy="12" r="9"/><path d="M15.5 8.5c-.8-.8-1.8-1.2-3.2-1.2-1.7 0-2.9.8-2.9 2.1 0 3.2 6.1 1.2 6.1 4.6 0 1.4-1.3 2.5-3.2 2.5-1.5 0-2.8-.5-3.7-1.5M12 5v14"/></svg></span></div><div class="metric-value" id="krakenUsd">—</div><div class="metric-foot" id="krakenStatus">Authenticated balance status</div></div>
      <div class="card metric"><div class="metric-top"><span>ENGINE MODE</span><span class="metric-icon"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M12 3v3M12 18v3M4.2 6.2l2.1 2.1M17.7 17.7l2.1 2.1M3 12h3M18 12h3M4.2 17.8l2.1-2.1M17.7 6.3l2.1-2.1"/><circle cx="12" cy="12" r="4"/></svg></span></div><div class="metric-value" id="engineMode">—</div><div class="metric-foot" id="engineFoot">Paper engine state</div></div>
      <div class="card metric"><div class="metric-top"><span>TRACKED OPEN ORDERS</span><span class="metric-icon"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M4 5h16v14H4zM8 9h8M8 13h5"/><path d="m16 16 2 2 3-4"/></svg></span></div><div class="metric-value" id="openOrders">—</div><div class="metric-foot" id="orderFoot">Persisted order intents</div></div>
    </section>

    <section class="grid content-grid">
      <div class="card">
        <div class="card-head"><div><div class="card-title">Market performance</div><div class="card-desc">Latest stored Kraken spot prices · selected market</div><div class="chart-stat"><span class="chart-price" id="chartPrice">—</span><span class="chart-change" id="chartMeta">No price data</span></div></div><div class="chart-toolbar"><button class="chart-tab active" data-symbol="BTC/USD">BTC</button><button class="chart-tab" data-symbol="QNT/USD">QNT</button></div></div>
        <div class="chart-wrap"><div class="canvas-box"><canvas id="priceChart" aria-label="Market price history"></canvas></div><div class="chart-legend"><span><i class="legend-dot"></i><span id="chartLegend">BTC/USD price</span></span><span>Source: local Kraken market history</span></div></div>
      </div>
      <div class="side-stack">
        <div class="card" id="safety">
          <div class="card-head"><div><div class="card-title">Live safety center</div><div class="card-desc">Independent real-order protection gates</div></div><span class="tag neutral" id="safetyTag">LOCKED</span></div>
          <div class="safety-body"><div class="safety-banner"><div class="shield"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M12 3 20 6v5c0 5-3.5 8.5-8 10-4.5-1.5-8-5-8-10V6z"/><path d="M9 12h6"/></svg></div><div><div class="safety-title" id="safetyTitle">Real execution is locked</div><div class="safety-copy" id="safetyCopy">The environment switch, persisted arming and safety state are checked separately.</div></div></div><div class="safety-stats"><div class="safety-stat"><label>Environment switch</label><strong id="envGate">OFF</strong></div><div class="safety-stat"><label>Persisted arming</label><strong id="armGate">OFF</strong></div><div class="safety-stat"><label>Emergency latch</label><strong id="emergencyGate">ON</strong></div><div class="safety-stat"><label>Safety halt</label><strong id="haltGate">ON</strong></div></div></div>
        </div>
        <div class="card"><div class="card-head"><div><div class="card-title">Engine controls</div><div class="card-desc">Paper controls and staged, authenticated live controls</div></div><span class="tag" id="paperTag">PAPER MODE</span></div><div class="control-body"><p class="control-note">Live activation requires typed confirmation, fresh authenticated Kraken balance/open-order checks and sufficient USD. Enabling live can submit real orders.</p><div class="control-buttons"><button class="control-btn primary" data-action="start">START PAPER</button><button class="control-btn" data-action="pause">PAUSE ALL</button><button class="control-btn" data-action="hold">HOLD ENTRIES</button><button class="control-btn danger" data-action="emergency_stop">EMERGENCY STOP</button><button class="control-btn" data-action="clear_emergency">CLEAR EMERGENCY LATCH</button><button class="control-btn" data-action="arm_live">ARM LIVE (LOCKED)</button><button class="control-btn danger" data-action="enable_live">ENABLE REAL TRADING</button></div><div class="control-message" id="controlMessage">Live execution remains locked until all independent gates pass.</div></div></div>
      </div>
    </section>

    <section class="grid lower-grid">
      <div class="card" id="markets"><div class="card-head"><div><div class="card-title">Market watch</div><div class="card-desc">Indicator snapshot from the latest stored closed candles</div></div><span class="tag neutral">2 SPOT MARKETS</span></div><div class="table-wrap"><table><thead><tr><th>Market</th><th>Price</th><th>RSI 14</th><th>EMA 20</th><th>EMA 50</th><th>Bias</th></tr></thead><tbody id="marketRows"><tr><td colspan="6" class="empty">Loading market data…</td></tr></tbody></table></div></div>
      <div class="card" id="portfolio"><div class="card-head"><div><div class="card-title">Paper allocation</div><div class="card-desc">Virtual portfolio composition · not Kraken holdings</div></div></div><div class="allocation"><div class="allocation-summary"><div><div class="allocation-label">Estimated paper equity</div><div class="allocation-total" id="allocationTotal">—</div></div><span class="tag neutral" id="allocationPnl">—</span></div><div id="allocationRows"><div class="empty">Waiting for portfolio data…</div></div></div></div>
    </section>

    <section class="card activity" id="activity"><div class="card-head"><div><div class="card-title">Recent activity</div><div class="card-desc">Latest paper and verified live fill records</div></div><span class="tag neutral" id="activityCount">0 EVENTS</span></div><div class="activity-list" id="activityRows"><div class="empty">No transactions recorded.</div></div></section>
    <div class="footer"><span>Northstar Terminal · private dashboard · authenticated account display and guarded controls</span><span id="lastUpdated">Waiting for data…</span></div>
  </main>
</div>
<script>
const $ = (id) => document.getElementById(id);
let currentData = null;
let selectedSymbol = 'BTC/USD';
const fmtMoney = (v) => Number.isFinite(Number(v)) ? '$' + Number(v).toLocaleString(undefined,{minimumFractionDigits:2,maximumFractionDigits:2}) : '—';
const fmtPrice = (v) => Number.isFinite(Number(v)) ? '$' + Number(v).toLocaleString(undefined,{minimumFractionDigits:2,maximumFractionDigits:4}) : '—';
const fmtQty = (v) => Number(v || 0).toLocaleString(undefined,{maximumFractionDigits:8});
function node(tag, text, cls){const el=document.createElement(tag);if(text!==undefined)el.textContent=String(text);if(cls)el.className=cls;return el;}
function set(id,value){$(id).textContent=value;}
function pill(id,text,cls){const e=$(id);e.textContent=text;e.className='tag '+cls;}

function renderMarkets(markets){const body=$('marketRows');body.replaceChildren();if(!markets.length){const tr=node('tr');const td=node('td','No market history available yet.','empty');td.colSpan=6;tr.append(td);body.append(tr);return;}
  markets.forEach(m=>{const tr=node('tr');const td0=node('td');const wrap=node('div',undefined,'asset-cell');const coin=node('span',m.symbol.startsWith('BTC')?'₿':'Q','coin '+(m.symbol.startsWith('QNT')?'qnt':''));wrap.append(coin,node('span',m.symbol));td0.append(wrap);tr.append(td0);tr.append(node('td',fmtPrice(m.price)));tr.append(node('td',m.rsi==null?'—':Number(m.rsi).toFixed(2)));tr.append(node('td',fmtPrice(m.ema20)));tr.append(node('td',fmtPrice(m.ema50)));let bias='WAIT',cls='neutral';if(Number(m.ema20)>Number(m.ema50)){bias='BULLISH';cls='';}else if(Number(m.ema20)<Number(m.ema50)){bias='BEARISH';cls='bear';}tr.append(node('td',bias,'tag '+cls));body.append(tr);});}
function renderBalances(exchange){const dot=$('sideDot');if(exchange.connected){dot.className='dot ok';set('sideConnection','Kraken connected');set('sideCopy','Authenticated account balance retrieved');set('krakenUsd',fmtMoney(exchange.usd_free));set('krakenStatus','Authenticated private balance · USD available');}else{dot.className='dot';set('sideConnection',exchange.configured?'Kraken unavailable':'Kraken not configured');set('sideCopy',exchange.error||'Add API credentials in your local .env file');set('krakenUsd','—');set('krakenStatus',exchange.error||'API credentials not configured');}}
function renderSafety(s){const liveOn=s.live_active;set('modePill',liveOn?'LIVE EXECUTION ACTIVE':'LIVE EXECUTION LOCKED');$('modePill').parentElement.style.borderColor=liveOn?'rgba(255,109,132,.35)':'rgba(243,197,106,.25)';$('modePill').parentElement.style.color=liveOn?'var(--red)':'var(--amber)';pill('safetyTag',liveOn?'ACTIVE':'LOCKED',liveOn?'bear':'neutral');set('safetyTitle',liveOn?'Live execution gates are open':'Real order execution is locked');set('safetyCopy',s.halt_reason|| (s.live_active?'The environment and persisted safety gates currently permit execution.':'Live controls require typed confirmation, fresh authenticated Kraken checks, no open orders and sufficient USD.'));set('envGate',s.env_enabled?'ON':'OFF');set('armGate',s.live_armed?'ON':'OFF');set('emergencyGate',s.emergency_stop_latched?'ON':'OFF');set('haltGate',s.halted?'ON':'OFF');set('engineMode',s.paper_enabled?'PAPER RUNNING':'PAPER PAUSED');set('engineFoot',s.paper_hold_entries?'Paper entries are held':'Paper entries enabled');set('openOrders',String(s.open_orders));set('orderFoot',s.open_orders?'Pending or unresolved orders are tracked':'No tracked live orders');pill('paperTag',s.paper_enabled?'PAPER RUNNING':'PAPER PAUSED',s.paper_enabled?'':'neutral');}
function renderAllocation(p){set('allocationTotal',fmtMoney(p.equity));const pct=p.pnl_pct; pill('allocationPnl',(pct>=0?'+':'')+pct.toFixed(2)+'%',pct>=0?'':'bear');const items=[{name:'USD cash',value:p.cash,cls:'cash',label:'USD'},{name:'BTC position',value:p.values['BTC/USD']||0,cls:'',label:'BTC'},{name:'QNT position',value:p.values['QNT/USD']||0,cls:'qnt',label:'QNT'}];const root=$('allocationRows');root.replaceChildren();items.forEach(it=>{const row=node('div',undefined,'allocation-row');const meta=node('div',undefined,'allocation-meta');meta.append(node('span',it.name),node('span',fmtMoney(it.value)+' · '+(p.equity>0?(it.value/p.equity*100).toFixed(1):'0.0')+'%'));const bar=node('div',undefined,'bar '+it.cls);const fill=node('span');fill.style.width=(p.equity>0?Math.max(0,Math.min(100,it.value/p.equity*100)):0)+'%';bar.append(fill);row.append(meta,bar);root.append(row);});}
function renderActivity(items){const root=$('activityRows');root.replaceChildren();set('activityCount',items.length+' EVENTS');if(!items.length){root.append(node('div','No transactions recorded.','empty'));return;}items.slice(0,8).forEach(item=>{const row=node('div',undefined,'activity-item');const isSell=String(item.type||'').toUpperCase().includes('SELL');row.append(node('div',isSell?'↓':'↑','activity-icon '+(isSell?'sell':'')));const main=node('div');main.append(node('div',(item.type||'ACTIVITY')+' · '+(item.symbol||'—'),'activity-main'));main.append(node('div',(item.quantity?fmtQty(item.quantity)+' units · ':'')+(item.time||item.candle_time||'Time unavailable'),'activity-sub'));const amount=item.cost_usd?fmtMoney(item.cost_usd):'';row.append(main,node('div',amount,'activity-value'));root.append(row);});}
function drawChart(){const canvas=$('priceChart');if(!canvas||!currentData)return;const rect=canvas.getBoundingClientRect();const dpr=window.devicePixelRatio||1;canvas.width=Math.max(1,rect.width*dpr);canvas.height=Math.max(1,rect.height*dpr);const ctx=canvas.getContext('2d');ctx.scale(dpr,dpr);const w=rect.width,h=rect.height;ctx.clearRect(0,0,w,h);const series=(currentData.market_series||{})[selectedSymbol]||[];if(series.length<2){ctx.fillStyle='#8191a9';ctx.font='12px system-ui';ctx.fillText('More closed-candle history is needed to draw this chart.',18,h/2);return;}const values=series.map(x=>Number(x.price)).filter(Number.isFinite);const min=Math.min(...values),max=Math.max(...values);const spread=(max-min)||max*.001||1;const pad={l:14,r:12,t:16,b:22};const x=i=>pad.l+(w-pad.l-pad.r)*(i/(values.length-1));const y=v=>pad.t+(h-pad.t-pad.b)*(1-(v-min)/spread);ctx.strokeStyle='rgba(125,155,192,.12)';ctx.lineWidth=1;for(let i=0;i<4;i++){const gy=pad.t+(h-pad.t-pad.b)*i/3;ctx.beginPath();ctx.moveTo(pad.l,gy);ctx.lineTo(w-pad.r,gy);ctx.stroke();}const gradient=ctx.createLinearGradient(0,pad.t,0,h-pad.b);gradient.addColorStop(0,'rgba(92,225,230,.24)');gradient.addColorStop(1,'rgba(92,225,230,0)');ctx.beginPath();values.forEach((v,i)=>i?ctx.lineTo(x(i),y(v)):ctx.moveTo(x(i),y(v)));ctx.lineTo(x(values.length-1),h-pad.b);ctx.lineTo(x(0),h-pad.b);ctx.closePath();ctx.fillStyle=gradient;ctx.fill();ctx.beginPath();values.forEach((v,i)=>i?ctx.lineTo(x(i),y(v)):ctx.moveTo(x(i),y(v)));ctx.strokeStyle='#61dedb';ctx.lineWidth=2.2;ctx.lineJoin='round';ctx.lineCap='round';ctx.shadowColor='rgba(92,225,230,.35)';ctx.shadowBlur=8;ctx.stroke();ctx.shadowBlur=0;const last=values[values.length-1];ctx.beginPath();ctx.arc(x(values.length-1),y(last),3.5,0,Math.PI*2);ctx.fillStyle='#b8fff3';ctx.fill();ctx.fillStyle='#8191a9';ctx.font='10px system-ui';ctx.fillText('LOW '+fmtPrice(min),pad.l,h-4);const right='HIGH '+fmtPrice(max);ctx.fillText(right,w-ctx.measureText(right).width-pad.r,h-4);set('chartPrice',fmtPrice(last));const first=values[0];const diff=first?(last/first-1)*100:0;set('chartMeta',(diff>=0?'+':'')+diff.toFixed(2)+'% across visible history');set('chartLegend',selectedSymbol+' price');}
function render(data){currentData=data;const p=data.paper;set('paperEquity',fmtMoney(p.equity));const pnl=p.equity-p.starting_balance;set('paperPnl',(pnl>=0?'+':'')+fmtMoney(pnl)+' ('+(p.pnl_pct>=0?'+':'')+p.pnl_pct.toFixed(2)+'%) from virtual start');renderBalances(data.exchange);renderSafety(data.safety);renderMarkets(data.markets);renderAllocation(p);renderActivity(data.transactions);const latest=data.markets.find(x=>x.symbol===selectedSymbol);if(latest){set('chartPrice',fmtPrice(latest.price));}drawChart();set('lastUpdated','Updated '+new Date(data.server_time).toLocaleTimeString());}
async function refresh(){try{const response=await fetch('/api/status',{cache:'no-store'});if(!response.ok)throw new Error('HTTP '+response.status);render(await response.json());}catch(error){set('lastUpdated','Dashboard data unavailable: '+error.message);}}
async function control(action){const typed={clear_emergency:'CLEAR EMERGENCY STOP',arm_live:'ARM NORTHSTAR LIVE',enable_live:'ENABLE REAL TRADING'};const labels={start:'Start the paper engine?',pause:'Pause all engines and lock live execution?',hold:'Hold new entries?',emergency_stop:'Latch the emergency stop?',clear_emergency:'Clear the emergency latch only after reviewing Kraken balances and open orders?',arm_live:'Arm live execution while keeping order submission disabled?',enable_live:'WARNING: this opens the final gate and permits real Kraken orders. Continue only if funded and ready?'};if(!window.confirm(labels[action]||'Confirm action?'))return;let confirmation;if(typed[action]){confirmation=window.prompt('Type exactly to confirm: '+typed[action]);if(confirmation!==typed[action]){set('controlMessage','Confirmation phrase did not match. No change made.');return;}}try{const response=await fetch('/api/control',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action,confirmation})});const result=await response.json();set('controlMessage',result.message||result.error||'Request completed');if(!response.ok)throw new Error(result.error||'Control request rejected');await refresh();}catch(error){set('controlMessage','Control request rejected: '+error.message);}}
document.querySelectorAll('.chart-tab').forEach(button=>button.addEventListener('click',()=>{document.querySelectorAll('.chart-tab').forEach(b=>b.classList.remove('active'));button.classList.add('active');selectedSymbol=button.dataset.symbol;drawChart();}));
document.querySelectorAll('[data-action]').forEach(button=>button.addEventListener('click',()=>control(button.dataset.action)));
$('refreshBtn').addEventListener('click',refresh);window.addEventListener('resize',()=>drawChart());refresh();setInterval(refresh,12000);
</script>
</body>
</html>"""


def read_json(path, default):
    try:
        with Path(path).open("r", encoding="utf-8") as file:
            value = json.load(file)
        return value
    except (OSError, json.JSONDecodeError):
        return default


def _safe_number(value, default=0.0):
    try:
        number = float(value)
        return number if number == number and abs(number) != float("inf") else default
    except (TypeError, ValueError, OverflowError):
        return default


def _get_exchange_snapshot():
    api_key = os.getenv("KRAKEN_API_KEY", "").strip()
    api_secret = os.getenv("KRAKEN_API_SECRET", "").strip()
    configured = bool(api_key and api_secret)
    if not configured:
        return {"configured": False, "connected": False, "usd_free": 0.0,
                "balances": [], "error": "Kraken API credentials are not configured."}

    now = __import__("time").monotonic()
    with _balance_lock:
        if _balance_cache["payload"] is not None and now - _balance_cache["time"] < 10:
            return _balance_cache["payload"]
        try:
            import ccxt
            exchange = ccxt.kraken({
                "apiKey": api_key,
                "secret": api_secret,
                "enableRateLimit": True,
                "timeout": 15000,
            })
            balance = exchange.fetch_balance()
            balances = []
            for asset, total_value in (balance.get("total") or {}).items():
                total = _safe_number(total_value)
                free = _safe_number((balance.get("free") or {}).get(asset))
                if total > 0:
                    balances.append({"asset": str(asset), "total": total, "free": free})
            balances.sort(key=lambda item: item["asset"])
            payload = {
                "configured": True,
                "connected": True,
                "usd_free": _safe_number((balance.get("free") or {}).get("USD")),
                "balances": balances,
                "error": "",
            }
        except Exception as exc:
            payload = {
                "configured": True,
                "connected": False,
                "usd_free": 0.0,
                "balances": [],
                "error": f"Authenticated Kraken balance unavailable ({type(exc).__name__}).",
            }
        _balance_cache["time"] = now
        _balance_cache["payload"] = payload
        return payload


def _get_live_activation_snapshot():
    """Fresh private Kraken checks; fail closed if balance or open orders cannot be read."""
    api_key = os.getenv("KRAKEN_API_KEY", "").strip()
    api_secret = os.getenv("KRAKEN_API_SECRET", "").strip()
    if not (api_key and api_secret):
        return {"configured": False, "connected": False, "usd_free": 0.0,
                "open_orders": None, "error": "Kraken API credentials are not configured."}
    try:
        import ccxt
        exchange = ccxt.kraken({
            "apiKey": api_key, "secret": api_secret,
            "enableRateLimit": True, "timeout": 15000,
        })
        balance = exchange.fetch_balance()
        usd_free = _safe_number((balance.get("free") or {}).get("USD"))
        open_orders = []
        for symbol in SYMBOLS:
            open_orders.extend(exchange.fetch_open_orders(symbol))
        return {"configured": True, "connected": True, "usd_free": usd_free,
                "open_orders": len(open_orders), "error": ""}
    except Exception as exc:
        app.logger.warning("Live activation account check failed: %s", type(exc).__name__)
        return {"configured": True, "connected": False, "usd_free": 0.0,
                "open_orders": None,
                "error": f"Authenticated Kraken balance/open-order check failed ({type(exc).__name__})."}


def _market_snapshot(history):
    latest = {}
    histories = {symbol: {} for symbol in SYMBOLS}
    for item in history if isinstance(history, list) else []:
        if not isinstance(item, dict):
            continue
        symbol = item.get("symbol")
        if symbol not in SYMBOLS:
            continue
        key = str(item.get("candle_time") or item.get("time") or "")
        if not key:
            continue
        histories[symbol][key] = item
        previous = latest.get(symbol)
        if previous is None or key >= str(previous.get("candle_time") or previous.get("time") or ""):
            latest[symbol] = item

    markets = []
    market_series = {}
    for symbol in SYMBOLS:
        item = latest.get(symbol)
        if item:
            markets.append({
                "symbol": symbol,
                "price": _safe_number(item.get("price")),
                "rsi": item.get("rsi"),
                "ema20": item.get("ema20"),
                "ema50": item.get("ema50"),
                "candle_time": item.get("candle_time") or item.get("time"),
            })
        ordered = sorted(histories[symbol].items(), key=lambda pair: pair[0])[-120:]
        market_series[symbol] = [
            {"time": key, "price": _safe_number(value.get("price"))}
            for key, value in ordered if _safe_number(value.get("price")) > 0
        ]
    return markets, market_series


def _paper_snapshot(paper, markets):
    prices = {item["symbol"]: _safe_number(item.get("price")) for item in markets}
    cash = _safe_number(paper.get("virtual_usdt", paper.get("virtual_usd", 0)))
    starting = _safe_number(paper.get("starting_balance"), 1000.0)
    positions = paper.get("positions") if isinstance(paper.get("positions"), dict) else {}
    values = {}
    equity = cash
    for symbol in SYMBOLS:
        position = positions.get(symbol, {})
        amount = _safe_number(position.get("amount")) if isinstance(position, dict) else 0.0
        value = amount * prices.get(symbol, 0.0)
        values[symbol] = value
        equity += value
    pnl = equity - starting
    return {
        "cash": cash,
        "starting_balance": starting,
        "equity": equity,
        "pnl": pnl,
        "pnl_pct": (pnl / starting * 100) if starting > 0 else 0.0,
        "values": values,
        "positions": positions,
    }


def _api_authorized():
    """Fail-closed shared-secret authentication for the private bot API."""
    expected = os.getenv("DASHBOARD_API_TOKEN", "").strip()
    supplied = request.headers.get("X-Dashboard-API-Token", "").strip()
    return bool(expected and supplied and hmac.compare_digest(expected, supplied))


def _require_api_auth():
    if not _api_authorized():
        return jsonify({"error": "Unauthorized dashboard API request."}), 401
    return None


@app.after_request
def add_security_headers(response):
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = "default-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'"
    return response


@app.route("/api/health")
def api_health():
    auth_error = _require_api_auth()
    if auth_error:
        return auth_error
    return jsonify({"ok": True, "service": "northstar-dashboard-api"})


@app.route("/")
def dashboard():
    return jsonify({
        "service": "northstar-dashboard-api",
        "status": "online",
        "frontend": "Cloudflare Workers",
    })


@app.route("/api/status")
def status():
    auth_error = _require_api_auth()
    if auth_error:
        return auth_error
    live = read_json(LIVE_STATE_FILE, {
        "enabled": False, "halted": True, "live_armed": False,
        "emergency_stop_latched": True, "paper_enabled": False,
        "hold_entries": True, "open_orders": {}, "positions": {},
        "transactions": [], "halt_reason": "Live state has not been initialized.",
    })
    paper = read_json(PAPER_STATE_FILE, {
        "starting_balance": 1000.0, "virtual_usdt": 1000.0,
        "positions": {}, "transactions": [],
    })
    history = read_json(HISTORY_FILE, [])
    if not isinstance(live, dict):
        live = {"enabled": False, "halted": True, "live_armed": False, "emergency_stop_latched": True}
    if not isinstance(paper, dict):
        paper = {"starting_balance": 1000.0, "virtual_usdt": 1000.0, "positions": {}, "transactions": []}

    markets, market_series = _market_snapshot(history)
    paper_data = _paper_snapshot(paper, markets)
    open_orders = live.get("open_orders") if isinstance(live.get("open_orders"), dict) else {}
    live_env = os.getenv("LIVE_TRADING", "false").strip().lower() == "true"
    live_armed = bool(live.get("live_armed", False))
    enabled = bool(live.get("enabled", False))
    halted = bool(live.get("halted", True))
    emergency = bool(live.get("emergency_stop_latched", True))
    safety = {
        "env_enabled": live_env,
        "live_armed": live_armed,
        "enabled": enabled,
        "halted": halted,
        "emergency_stop_latched": emergency,
        "live_active": live_env and live_armed and enabled and not halted and not emergency,
        "paper_enabled": bool(live.get("paper_enabled", False)),
        "paper_hold_entries": bool(live.get("paper_hold_entries", live.get("hold_entries", True))),
        "hold_entries": bool(live.get("hold_entries", True)),
        "open_orders": len(open_orders),
        "halt_reason": live.get("halt_reason", ""),
    }
    transactions = []
    for item in paper.get("transactions", []) if isinstance(paper.get("transactions"), list) else []:
        if isinstance(item, dict):
            transactions.append(dict(item))
    for item in live.get("transactions", []) if isinstance(live.get("transactions"), list) else []:
        if isinstance(item, dict):
            transactions.append(dict(item))
    transactions.sort(key=lambda item: str(item.get("time") or item.get("candle_time") or ""), reverse=True)

    return jsonify({
        "server_time": datetime.now(timezone.utc).isoformat(),
        "markets": markets,
        "market_series": market_series,
        "paper": paper_data,
        "safety": safety,
        "exchange": _get_exchange_snapshot(),
        "transactions": transactions[:8],
    })


@app.route("/api/control", methods=["POST"])
def control():
    auth_error = _require_api_auth()
    if auth_error:
        return auth_error

    data = request.get_json(silent=True) or {}
    action = data.get("action")
    allowed_actions = ("start", "pause", "hold", "emergency_stop",
                       "clear_emergency", "arm_live", "enable_live")
    if action not in allowed_actions:
        return jsonify({"error": "Invalid control action."}), 400

    activation = None
    if action in ("clear_emergency", "arm_live", "enable_live"):
        activation = _get_live_activation_snapshot()
        if not activation.get("connected") or activation.get("open_orders") is None:
            return jsonify({"error": activation.get("error") or "Kraken account checks failed."}), 409

    try:
        with state_file_lock(LIVE_STATE_FILE):
            if LIVE_STATE_FILE.exists():
                live = read_json(LIVE_STATE_FILE, None)
                if not isinstance(live, dict):
                    return jsonify({"error": "Live state is corrupt or unreadable; dashboard controls are disabled until manual repair."}), 409
            else:
                live = {
                    "enabled": False, "halted": True, "live_armed": False,
                    "emergency_stop_latched": True, "paper_enabled": False,
                    "hold_entries": True, "paper_hold_entries": True,
                    "open_orders": {}, "positions": {},
                    "transactions": [], "live_last_processed_candles": {},
                }

            live_env = os.getenv("LIVE_TRADING", "false").strip().lower() == "true"
            max_position = _safe_number(os.getenv("MAX_POSITION_USD", "25"), 25.0)
            minimum_live_usd = max(0.01, _safe_number(os.getenv("MIN_LIVE_USD", str(max_position)), max_position))
            message = apply_control(
                live, action, data.get("confirmation"),
                live_env=live_env,
                credentials_configured=bool(activation and activation.get("configured")),
                exchange_connected=bool(activation and activation.get("connected")),
                exchange_open_orders=(activation or {}).get("open_orders", 0),
                usd_free=(activation or {}).get("usd_free", 0.0),
                minimum_live_usd=minimum_live_usd,
            )

            temp_file = LIVE_STATE_FILE.with_suffix(LIVE_STATE_FILE.suffix + ".tmp")
            LIVE_STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
            with temp_file.open("w", encoding="utf-8") as file:
                json.dump(live, file, indent=2, allow_nan=False)
                file.flush()
                os.fsync(file.fileno())
            os.replace(temp_file, LIVE_STATE_FILE)
    except ValueError as exc:
        # A rejected live-enable request must persist a fail-closed state.
        if action == "enable_live":
            try:
                with state_file_lock(LIVE_STATE_FILE):
                    current = read_json(LIVE_STATE_FILE, None)
                    if not isinstance(current, dict):
                        return jsonify({
                            "error": "Live activation rejected and state could not be safely verified."
                        }), 409

                    current["enabled"] = False
                    current["halted"] = True
                    current["hold_entries"] = True
                    current["halt_reason"] = f"Live activation rejected: {exc}"

                    temp_file = LIVE_STATE_FILE.with_suffix(
                        LIVE_STATE_FILE.suffix + ".tmp"
                    )
                    with temp_file.open("w", encoding="utf-8") as file:
                        json.dump(current, file, indent=2, allow_nan=False)
                        file.flush()
                        os.fsync(file.fileno())
                    os.replace(temp_file, LIVE_STATE_FILE)
            except (OSError, TimeoutError):
                app.logger.exception("Could not persist fail-closed live state")
                return jsonify({
                    "error": "Live activation rejected; failed to persist safety state."
                }), 500

        return jsonify({"error": str(exc)}), 400
    except TimeoutError:
        return jsonify({"error": "Live-state file is busy; retry after the current operation completes."}), 409
    except OSError:
        app.logger.exception("Could not save dashboard control state")
        return jsonify({"error": "Could not save control state."}), 500

    return jsonify({"message": message, "paper_enabled": bool(live.get("paper_enabled")),
                    "paper_hold_entries": bool(live.get("paper_hold_entries", True)),
                    "live_enabled": bool(live.get("enabled")),
                    "live_armed": bool(live.get("live_armed")),
                    "live_halted": bool(live.get("halted")),
                    "emergency_stop_latched": bool(live.get("emergency_stop_latched"))})


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.getenv("DASHBOARD_PORT", "5000")), debug=False)
