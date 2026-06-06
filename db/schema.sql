-- Paper Trader — Supabase Schema
-- Run this in the Supabase SQL editor to create all tables.

-- ── Positions ──────────────────────────────────────────────────────────────
-- One row per paper trade, open or closed.

create table if not exists positions (
  id             text primary key,
  symbol         text        not null,
  asset_class    text        not null,
  direction      text        not null check (direction in ('LONG', 'SHORT')),
  entry_price    numeric     not null,
  size_usd       numeric     not null,
  qty            numeric     not null,
  tp_price       numeric     not null,
  sl_price       numeric     not null,
  current_price  numeric,
  unrealised_pnl numeric     default 0,
  realised_pnl   numeric,
  status         text        not null default 'open' check (status in ('open', 'closed')),
  close_reason   text        check (close_reason in ('TP', 'SL', 'manual')),
  opened_at      timestamptz not null default now(),
  closed_at      timestamptz
);

-- ── Equity snapshots ──────────────────────────────────────────────────────
-- One row per agent tick — used to draw the equity curve chart.

create table if not exists equity_snapshots (
  id             bigserial primary key,
  equity         numeric     not null,
  realised_pnl   numeric,
  unrealised_pnl numeric,
  open_positions int,
  timestamp      timestamptz not null default now()
);

-- ── Signals log ───────────────────────────────────────────────────────────
-- Every BUY/SELL signal the agent computed (including ones it didn't act on).

create table if not exists signals_log (
  id           bigserial primary key,
  symbol       text    not null,
  asset_class  text    not null,
  signal       text    not null,
  rsi          numeric,
  macd_value   numeric,
  macd_dir     text,
  acted_on     boolean default false,
  computed_at  timestamptz not null default now()
);

-- ── Indexes for dashboard queries ─────────────────────────────────────────

create index if not exists idx_positions_status   on positions (status);
create index if not exists idx_positions_symbol   on positions (symbol);
create index if not exists idx_equity_timestamp   on equity_snapshots (timestamp desc);
create index if not exists idx_signals_computed   on signals_log (computed_at desc);

-- ── Enable realtime (for live dashboard updates) ──────────────────────────

alter publication supabase_realtime add table positions;
alter publication supabase_realtime add table equity_snapshots;
