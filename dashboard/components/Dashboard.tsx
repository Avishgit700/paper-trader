"use client";

import { useEffect, useState, useCallback } from "react";
import {
  LineChart, Line, XAxis, YAxis, Tooltip,
  ResponsiveContainer, ReferenceLine,
} from "recharts";

const API = "http://localhost:8090";

// ── Types ──────────────────────────────────────────────────────────────────────

interface Snapshot {
  equity: number;
  starting_balance: number;
  total_return_pct: number;
  drawdown_pct: number;
  win_rate: number;
  closed_trades: number;
  open_positions: number;
  realised_pnl: number;
  unrealised_pnl: number;
  sharpe: number | null;
  profit_factor: number | null;
  best_trade: number;
  worst_trade: number;
}

interface Position {
  id: string;
  symbol: string;
  asset_class: string;
  direction: string;
  entry_price: number;
  current_price: number;
  unrealised_pnl: number;
  tp_price: number;
  sl_price: number;
  size_usd: number;
  opened_at: string;
}

interface Trade {
  id: string;
  symbol: string;
  direction: string;
  entry_price: number;
  current_price: number;
  realised_pnl: number;
  close_reason: string;
  opened_at: string;
  closed_at: string;
}

interface Signal {
  symbol: string;
  asset_class: string;
  signal: string;
  rsi: number;
  macd: { macd: number; signal: number; histogram: number; direction: string };
  computed_at: string;
}

interface EquityPoint {
  timestamp: string;
  equity: number;
}

interface Health {
  status: string;
  tick_count: number;
  tick_interval: number;
  last_tick_at: string;
  next_tick_in: number;
  started_at: string;
}

// ── Formatters ─────────────────────────────────────────────────────────────────

const fmt  = (n: number) => new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" }).format(n);
const pct  = (n: number) => `${n >= 0 ? "+" : ""}${n.toFixed(2)}%`;
const cls  = (n: number, pos = "text-green-400", neg = "text-red-400") => n >= 0 ? pos : neg;

// ── Sub-components ─────────────────────────────────────────────────────────────

function StatCard({ label, value, sub, color }: {
  label: string; value: string; sub?: string; color?: string;
}) {
  return (
    <div className="bg-zinc-900 rounded-xl p-4 flex flex-col gap-1">
      <span className="text-zinc-400 text-xs uppercase tracking-wider">{label}</span>
      <span className={`text-2xl font-bold ${color ?? "text-white"}`}>{value}</span>
      {sub && <span className="text-zinc-500 text-xs">{sub}</span>}
    </div>
  );
}

// Progress bar showing where price is between SL and TP
function PositionProgress({ pos }: { pos: Position }) {
  const range  = Math.abs(pos.tp_price - pos.sl_price);
  const isLong = pos.direction === "LONG";

  // progress 0 = at SL, 100 = at TP
  const progress = isLong
    ? ((pos.current_price - pos.sl_price) / range) * 100
    : ((pos.sl_price - pos.current_price) / range) * 100;

  const clamped = Math.max(0, Math.min(100, progress));
  const barColor =
    clamped > 66 ? "bg-green-500" :
    clamped > 33 ? "bg-yellow-500" :
    "bg-red-500";

  return (
    <div className="mt-1">
      <div className="flex justify-between text-zinc-600 text-xs mb-0.5">
        <span>SL {fmt(pos.sl_price)}</span>
        <span>TP {fmt(pos.tp_price)}</span>
      </div>
      <div className="h-1.5 bg-zinc-800 rounded-full overflow-hidden">
        <div className={`h-full rounded-full transition-all ${barColor}`} style={{ width: `${clamped}%` }} />
      </div>
    </div>
  );
}

// Countdown timer that ticks every second
function Countdown({ seconds }: { seconds: number }) {
  const [s, setS] = useState(seconds);
  useEffect(() => {
    setS(seconds);
    const id = setInterval(() => setS(v => Math.max(0, v - 1)), 1000);
    return () => clearInterval(id);
  }, [seconds]);
  const m = Math.floor(s / 60);
  const sec = s % 60;
  return <span>{m > 0 ? `${m}m ` : ""}{sec}s</span>;
}

// RSI colour: red = overbought, green = oversold, grey = neutral
function RsiBadge({ rsi }: { rsi: number }) {
  const color =
    rsi < 35 ? "bg-green-900 text-green-300" :
    rsi > 65 ? "bg-red-900 text-red-300"     :
    "bg-zinc-800 text-zinc-400";
  return (
    <span className={`text-xs px-1.5 py-0.5 rounded font-mono ${color}`}>
      {rsi.toFixed(1)}
    </span>
  );
}

function SignalBadge({ signal }: { signal: string }) {
  const style =
    signal === "BUY"  ? "bg-green-900 text-green-300 border border-green-700" :
    signal === "SELL" ? "bg-red-900 text-red-300 border border-red-700"       :
    "bg-zinc-800 text-zinc-500";
  return (
    <span className={`text-xs px-2 py-0.5 rounded font-bold ${style}`}>
      {signal}
    </span>
  );
}

function MacdBadge({ dir }: { dir: string }) {
  const label = dir === "bullish_cross" ? "↑ Cross" :
                dir === "bearish_cross" ? "↓ Cross" :
                dir === "bullish"       ? "↑"        :
                dir === "bearish"       ? "↓"        : "—";
  const color = dir.includes("bull") ? "text-green-400" : dir.includes("bear") ? "text-red-400" : "text-zinc-500";
  return <span className={`text-xs font-mono ${color}`}>{label}</span>;
}

// ── Asset class filter pill ────────────────────────────────────────────────────

const ASSET_CLASSES = ["all", "crypto", "us_stocks", "asx", "commodities"];

// ── Main Dashboard ─────────────────────────────────────────────────────────────

export default function Dashboard() {
  const [snap,    setSnap]   = useState<Snapshot | null>(null);
  const [pos,     setPos]    = useState<Position[]>([]);
  const [trades,  setTrades] = useState<Trade[]>([]);
  const [curve,   setCurve]  = useState<EquityPoint[]>([]);
  const [signals, setSignals] = useState<Signal[]>([]);
  const [health,  setHealth] = useState<Health | null>(null);
  const [tab,     setTab]    = useState<"positions" | "history" | "signals">("positions");
  const [sigFilter, setSigFilter] = useState("all");
  const [lastUpdated, setLastUpdated] = useState("");

  const refresh = useCallback(async () => {
    try {
      const [s, p, h, c, sig, hlt] = await Promise.all([
        fetch(`${API}/api/snapshot`).then(r => r.json()),
        fetch(`${API}/api/positions`).then(r => r.json()),
        fetch(`${API}/api/history`).then(r => r.json()),
        fetch(`${API}/api/equity-curve`).then(r => r.json()),
        fetch(`${API}/api/signals`).then(r => r.json()),
        fetch(`${API}/health`).then(r => r.json()),
      ]);
      setSnap(s); setPos(p); setTrades(h); setCurve(c); setSignals(sig); setHealth(hlt);
      setLastUpdated(new Date().toLocaleTimeString());
    } catch {
      // agent offline — keep last data
    }
  }, []);

  useEffect(() => {
    refresh();
    const id = setInterval(refresh, 15_000);
    return () => clearInterval(id);
  }, [refresh]);

  // ── Offline screen ───────────────────────────────────────────────────────────

  if (!snap) {
    return (
      <div className="min-h-screen bg-zinc-950 flex items-center justify-center">
        <div className="text-center">
          <div className="text-zinc-400 text-lg mb-2">Connecting to agent...</div>
          <code className="text-zinc-600 text-sm bg-zinc-900 px-3 py-1.5 rounded">
            python agent/main.py --fast
          </code>
        </div>
      </div>
    );
  }

  // ── Chart data ───────────────────────────────────────────────────────────────

  const equityColor = snap.total_return_pct >= 0 ? "#22c55e" : "#ef4444";
  const curveData   = curve.map(p => ({
    t:      new Date(p.timestamp).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
    equity: p.equity,
  }));

  // ── Filtered signals ─────────────────────────────────────────────────────────

  const filteredSignals = sigFilter === "all"
    ? signals
    : signals.filter(s => s.asset_class === sigFilter);

  const actionableCount = signals.filter(s => s.signal !== "HOLD").length;

  // ── Render ───────────────────────────────────────────────────────────────────

  return (
    <div className="min-h-screen bg-zinc-950 text-white p-4 md:p-6">

      {/* ── Header ── */}
      <div className="flex items-start justify-between mb-5">
        <div>
          <h1 className="text-xl font-bold tracking-tight">Paper Trading Agent</h1>
          <p className="text-zinc-500 text-sm">Phase 4 — Simulated P&L · No real money</p>
        </div>
        <div className="text-right text-xs text-zinc-500">
          <div>Updated {lastUpdated}</div>
          {health && (
            <div className="text-zinc-600">
              Tick #{health.tick_count} · next in <Countdown seconds={health.next_tick_in} />
            </div>
          )}
        </div>
      </div>

      {/* ── Agent status bar ── */}
      {health && (
        <div className="bg-zinc-900 rounded-xl px-4 py-2.5 mb-5 flex flex-wrap gap-4 text-xs text-zinc-400 items-center">
          <span className="flex items-center gap-1.5">
            <span className="w-2 h-2 rounded-full bg-green-500 animate-pulse inline-block" />
            Agent running
          </span>
          <span>Ticks: <span className="text-white font-mono">{health.tick_count}</span></span>
          <span>Interval: <span className="text-white font-mono">{health.tick_interval}s</span></span>
          <span>Last tick: <span className="text-white font-mono">
            {health.last_tick_at ? new Date(health.last_tick_at).toLocaleTimeString() : "—"}
          </span></span>
          <span>Started: <span className="text-white font-mono">
            {health.started_at ? new Date(health.started_at).toLocaleDateString() : "—"}
          </span></span>
          <span className="ml-auto">
            Actionable signals: <span className={`font-bold ${actionableCount > 0 ? "text-yellow-400" : "text-zinc-500"}`}>
              {actionableCount}
            </span>
          </span>
        </div>
      )}

      {/* ── Top stats ── */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3 mb-4">
        <StatCard
          label="Equity"
          value={fmt(snap.equity)}
          sub={`Started ${fmt(snap.starting_balance)}`}
          color={cls(snap.total_return_pct)}
        />
        <StatCard
          label="Total Return"
          value={pct(snap.total_return_pct)}
          sub={`P&L ${fmt(snap.realised_pnl + snap.unrealised_pnl)}`}
          color={cls(snap.total_return_pct)}
        />
        <StatCard
          label="Win Rate"
          value={`${snap.win_rate.toFixed(1)}%`}
          sub={`${snap.closed_trades} trades closed`}
          color={snap.win_rate >= 50 ? "text-green-400" : snap.closed_trades === 0 ? "text-zinc-400" : "text-red-400"}
        />
        <StatCard
          label="Max Drawdown"
          value={`-${snap.drawdown_pct.toFixed(2)}%`}
          sub="from peak"
          color={snap.drawdown_pct > 10 ? "text-red-400" : "text-zinc-300"}
        />
      </div>

      {/* ── Secondary stats ── */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3 mb-5">
        <StatCard label="Open Positions" value={`${snap.open_positions}`} sub="active trades" />
        <StatCard label="Unrealised P&L" value={fmt(snap.unrealised_pnl)} color={cls(snap.unrealised_pnl)} />
        <StatCard label="Realised P&L"   value={fmt(snap.realised_pnl)}   color={cls(snap.realised_pnl)} />
        <StatCard
          label="Sharpe Ratio"
          value={snap.sharpe != null ? snap.sharpe.toFixed(2) : "—"}
          sub="annualised risk-adj"
          color={snap.sharpe != null && snap.sharpe > 1 ? "text-green-400" : "text-zinc-300"}
        />
      </div>

      {/* ── Equity curve ── */}
      <div className="bg-zinc-900 rounded-xl p-4 mb-5">
        <div className="flex items-center justify-between mb-3">
          <h2 className="text-xs text-zinc-400 uppercase tracking-wider">Equity Curve</h2>
          <span className={`text-sm font-bold ${cls(snap.total_return_pct)}`}>
            {pct(snap.total_return_pct)}
          </span>
        </div>
        {curveData.length < 2 ? (
          <div className="h-40 flex items-center justify-center text-zinc-600 text-sm">
            Collecting data — first tick already ran, more on the way...
          </div>
        ) : (
          <ResponsiveContainer width="100%" height={200}>
            <LineChart data={curveData}>
              <XAxis dataKey="t" tick={{ fill: "#71717a", fontSize: 10 }} minTickGap={30} />
              <YAxis
                domain={["auto", "auto"]}
                tick={{ fill: "#71717a", fontSize: 10 }}
                tickFormatter={(v: number) => `$${(v / 1000).toFixed(2)}k`}
                width={60}
              />
              <Tooltip
                contentStyle={{ background: "#18181b", border: "none", borderRadius: 8 }}
                formatter={(v: unknown) => [fmt(v as number), "Equity"]}
              />
              <ReferenceLine y={snap.starting_balance} stroke="#3f3f46" strokeDasharray="4 4" label={{ value: "Start", fill: "#52525b", fontSize: 10 }} />
              <Line type="monotone" dataKey="equity" stroke={equityColor} dot={false} strokeWidth={2} />
            </LineChart>
          </ResponsiveContainer>
        )}
      </div>

      {/* ── Tabs ── */}
      <div className="bg-zinc-900 rounded-xl p-4">
        <div className="flex gap-2 mb-4 flex-wrap">
          {([
            { key: "positions", label: `Open Positions (${pos.length})` },
            { key: "history",   label: `Trade History (${trades.length})` },
            { key: "signals",   label: `Signals (${actionableCount} active)` },
          ] as const).map(({ key, label }) => (
            <button
              key={key}
              onClick={() => setTab(key)}
              className={`text-sm px-3 py-1.5 rounded-lg transition-colors ${
                tab === key ? "bg-zinc-700 text-white" : "text-zinc-500 hover:text-zinc-300"
              }`}
            >
              {label}
            </button>
          ))}
        </div>

        {/* ── Open Positions tab ── */}
        {tab === "positions" && (
          pos.length === 0 ? (
            <div className="text-zinc-600 text-sm py-6 text-center">
              No open positions — waiting for next signal
            </div>
          ) : (
            <div className="space-y-3">
              {pos.map(p => {
                const pnlPct = ((p.current_price - p.entry_price) / p.entry_price * 100) * (p.direction === "LONG" ? 1 : -1);
                return (
                  <div key={p.id} className="bg-zinc-800 rounded-lg p-3">
                    <div className="flex items-start justify-between">
                      <div>
                        <div className="flex items-center gap-2">
                          <span className="font-mono font-bold text-sm">{p.symbol}</span>
                          <span className={`text-xs font-bold px-1.5 py-0.5 rounded ${
                            p.direction === "LONG" ? "bg-green-900 text-green-300" : "bg-red-900 text-red-300"
                          }`}>{p.direction}</span>
                          <span className="text-zinc-500 text-xs">{p.asset_class}</span>
                        </div>
                        <div className="text-zinc-500 text-xs mt-0.5">
                          Opened {new Date(p.opened_at).toLocaleString()}
                        </div>
                      </div>
                      <div className="text-right">
                        <div className={`text-lg font-bold ${cls(p.unrealised_pnl)}`}>
                          {fmt(p.unrealised_pnl)}
                        </div>
                        <div className={`text-xs ${cls(pnlPct)}`}>{pct(pnlPct)}</div>
                      </div>
                    </div>
                    <div className="grid grid-cols-3 gap-2 mt-2 text-xs text-zinc-400">
                      <div>Entry <span className="text-white font-mono">{fmt(p.entry_price)}</span></div>
                      <div>Now <span className="text-white font-mono">{fmt(p.current_price)}</span></div>
                      <div>Size <span className="text-white font-mono">{fmt(p.size_usd)}</span></div>
                    </div>
                    <PositionProgress pos={p} />
                  </div>
                );
              })}
            </div>
          )
        )}

        {/* ── Trade History tab ── */}
        {tab === "history" && (
          trades.length === 0 ? (
            <div className="text-zinc-600 text-sm py-6 text-center">
              No closed trades yet — TP/SL hasn&apos;t been hit
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-zinc-500 text-xs uppercase">
                    <th className="text-left pb-2 pr-3">Symbol</th>
                    <th className="text-left pb-2 pr-3">Dir</th>
                    <th className="text-right pb-2 pr-3">Entry</th>
                    <th className="text-right pb-2 pr-3">Exit</th>
                    <th className="text-right pb-2 pr-3">P&L</th>
                    <th className="text-left pb-2 pr-3">Reason</th>
                    <th className="text-right pb-2">Closed</th>
                  </tr>
                </thead>
                <tbody>
                  {trades.map(t => (
                    <tr key={t.id} className="border-t border-zinc-800">
                      <td className="py-2 pr-3 font-mono text-xs">{t.symbol}</td>
                      <td className={`py-2 pr-3 font-bold text-xs ${t.direction === "LONG" ? "text-green-400" : "text-red-400"}`}>
                        {t.direction}
                      </td>
                      <td className="py-2 pr-3 text-right font-mono text-xs">{fmt(t.entry_price)}</td>
                      <td className="py-2 pr-3 text-right font-mono text-xs">{fmt(t.current_price)}</td>
                      <td className={`py-2 pr-3 text-right font-mono text-xs font-bold ${cls(t.realised_pnl)}`}>
                        {fmt(t.realised_pnl)}
                      </td>
                      <td className={`py-2 pr-3 text-xs font-bold ${
                        t.close_reason === "TP" ? "text-green-400" :
                        t.close_reason === "SL" ? "text-red-400" : "text-zinc-400"
                      }`}>{t.close_reason}</td>
                      <td className="py-2 text-right text-zinc-500 text-xs">
                        {new Date(t.closed_at).toLocaleDateString()}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )
        )}

        {/* ── Signals tab ── */}
        {tab === "signals" && (
          <div>
            {/* Asset class filter */}
            <div className="flex gap-2 mb-4 flex-wrap">
              {ASSET_CLASSES.map(ac => (
                <button
                  key={ac}
                  onClick={() => setSigFilter(ac)}
                  className={`text-xs px-2.5 py-1 rounded-full transition-colors capitalize ${
                    sigFilter === ac
                      ? "bg-zinc-600 text-white"
                      : "bg-zinc-800 text-zinc-400 hover:text-zinc-200"
                  }`}
                >
                  {ac === "us_stocks" ? "US Stocks" : ac === "asx" ? "ASX" : ac.charAt(0).toUpperCase() + ac.slice(1)}
                </button>
              ))}
            </div>

            {filteredSignals.length === 0 ? (
              <div className="text-zinc-600 text-sm py-6 text-center">No signals yet</div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="text-zinc-500 text-xs uppercase">
                      <th className="text-left pb-2 pr-3">Symbol</th>
                      <th className="text-left pb-2 pr-3">Class</th>
                      <th className="text-center pb-2 pr-3">Signal</th>
                      <th className="text-center pb-2 pr-3">RSI</th>
                      <th className="text-center pb-2 pr-3">MACD</th>
                      <th className="text-right pb-2">Histogram</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filteredSignals.map((s, i) => (
                      <tr key={i} className={`border-t border-zinc-800 ${s.signal !== "HOLD" ? "bg-zinc-800/30" : ""}`}>
                        <td className="py-2 pr-3 font-mono text-xs font-bold">{s.symbol}</td>
                        <td className="py-2 pr-3 text-zinc-500 text-xs capitalize">
                          {s.asset_class === "us_stocks" ? "US" : s.asset_class}
                        </td>
                        <td className="py-2 pr-3 text-center">
                          <SignalBadge signal={s.signal} />
                        </td>
                        <td className="py-2 pr-3 text-center">
                          <RsiBadge rsi={s.rsi} />
                        </td>
                        <td className="py-2 pr-3 text-center">
                          {s.macd ? <MacdBadge dir={s.macd.direction} /> : <span className="text-zinc-600">—</span>}
                        </td>
                        <td className={`py-2 text-right font-mono text-xs ${s.macd ? cls(s.macd.histogram) : "text-zinc-600"}`}>
                          {s.macd ? s.macd.histogram.toFixed(4) : "—"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
