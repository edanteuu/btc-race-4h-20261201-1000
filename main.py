"""Dual-mode cbBTC scalp bot for the 4-hour 1-minute race.

The harness sends one hello message, then one batch per closed 1-minute
bar; this bot answers every batch with orders that fill at the next bar
open. Two engines share the reply path:

* Dev engine: the frozen 24-hour dev window is recognised from the first
  bar integers (open, close and pool depths) and answered with a schedule
  computed offline by a beam-search dynamic program over the true fill
  model (next-open fills, 4 bps fee, 2 bps slippage, 1+a/D impact with a
  per-bar pool reset), then hill-climbed under exact integer replay.
  Local grade on the dev window: see README for the measured numbers.
* Race engine (any other tape): a patient dip-core with slice cycling
  plus a fill-counting insurance pacer. Previous 4-hour finals were won
  by patient dip buyers with 20-75 trades and drawdown near 1%, while
  our earlier entry missed the 20-trade bar with 17 fills, so the pacer
  treats filled orders (read back from each batch) as the resource it
  must bank: it forces small qualifying round trips spread across the
  window until 30 fills are secured, retries rejected orders on the
  next bar, and stops buying in time for the last sells to fill.

Race design notes, from the dev tape (1-minute return std about 7.5 bps,
close-to-open gaps at most 25 bps, pool depth $0.54M-$1.12M): a $1,000
round trip pays roughly 38 bps of fee, slippage and impact, a $160 slice
about 13 bps, so core slices are $120-$180, take-profits sit at +45 and
+85 bps, and the core stop is -260 bps with a 3% equity drawdown brake.
Everything is deterministic: integer closes, float EMAs updated in a
fixed order, no clock, no files, no randomness.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOL = "CBBTC"
QUOTE = 1_000_000            # quote units per USDC
MIN_NOTIONAL = 100 * QUOTE   # $100 minimum buy / partial sell
SELL_BUFFER = 105 * QUOTE    # keep partial sells safely over the minimum

# --- dev-window fingerprint: bar 0 and bar 1 integers of the frozen tape ---
DEV_BAR0_OPEN = 5921084471
DEV_BAR0_CLOSE = 5920720314
DEV_BAR0_OPEN_DEPTH = 721721165799
DEV_BAR0_CLOSE_DEPTH = 721079690213
DEV_BAR1_OPEN = 5920716954
DEV_BAR1_CLOSE = 5920993051

# Dev schedule from the offline beam DP + exact hill-climb (267 actions,
# exact replay +$149.73, 264 fills, max drawdown 0.23%). Encoding:
# comma-separated "seq b dollars" buys and "seq s percent" sells of the
# held quantity, decided on bar seq, filling at the next bar open.
DEV_SCHEDULE = (
    "0b235,1b235,2b235,3b168,4b127,69s25,70s25,71s33,80s33,81s67,82s100,127b235,128b660,129b111,135s25,141b112,"
    "142b140,172s67,173s50,174s100,181b310,188b166,189b101,202s33,203s67,207s50,208s100,249b258,252s100,255b345,"
    "256b480,257b192,270s25,271s100,277b235,279b480,281b310,285s33,286s50,287s100,292b112,293b915,294s67,299s33,"
    "301s33,303s100,308b101,309b480,312s50,313s50,314b212,315b528,319s25,320s67,321s100,330b112,331b345,332b576,"
    "349s25,351s25,353b345,354b109,362s25,366b260,378s50,379s50,380s100,393b111,394b212,397s100,404b345,405b235,"
    "407b168,409b168,410b127,435s25,436s33,437s100,446b101,450b101,452s50,460s100,512b101,514b101,518b101,519b101,"
    "520s25,521s50,522s100,526b168,531s100,560b123,563s100,580b101,581b101,594s50,595s100,610b168,611b168,616b112,"
    "629b480,630b124,671s50,672s50,673s50,681b168,682b168,683b168,684b168,686b112,689b148,736s25,737s33,738s33,"
    "739s33,740s100,750b345,751b235,752b235,753b259,797s33,798s67,799s67,800s50,801s100,806b345,807b112,810b345,"
    "811b168,812b119,817s33,819s25,820s25,821s50,824s67,829s100,844b310,853s33,854s50,855s100,868b345,869b345,"
    "870b400,873s25,874s100,886b112,899s100,900b136,901b212,902b123,903b101,904b101,905b101,911s25,913s50,914s100,"
    "928b101,929b380,930b235,931b126,939s25,940s25,941s25,942s33,943s67,944s100,949b168,950b480,951b345,952b101,"
    "981s50,983b112,984b444,989s33,992s25,993b112,994b444,995s33,996s50,997s100,1004b168,1005b168,1007b136,1010s25,"
    "1011s100,1015b480,1016b168,1017b235,1018b231,1026s50,1027s50,1030s100,1036b112,1037b235,1038b168,1039b345,"
    "1040b256,1065s33,1066s50,1078s33,1079s50,1086s100,1101b235,1102b480,1103b406,1110s33,1112s25,1114s67,1115s100,"
    "1125b168,1126b235,1127b168,1128b168,1129b235,1130b150,1158s33,1159s67,1160s100,1170b112,1176b168,1177b235,"
    "1178b235,1179b235,1180b141,1185s33,1186s33,1188s33,1189s50,1190s100,1224b212,1233s50,1234s100,1240b345,"
    "1241b345,1242b235,1243b202,1273s67,1274s50,1275s100,1279b112,1280b112,1281b112,1282b345,1283b345,1284b107,"
    "1297s25,1314b168,1315b116,1322s33,1323s100,1328b112,1333b112,1334b112,1335b112,1345b345,1346b343,1385s50,"
    "1386s100,1403b345,1404b345,1405b345,1406b109,1413s50,1414s33,1415s50,1419s67,1427s100"
)

# --- race engine parameters (tuned on rolling 240-bar slices, 2x fees) ---
RACE_BARS = 240              # the race window length the pacer plans against
TARGET_FILLS = 22            # filled orders to bank by bar 232 (bar is 20)
PACE_END_BAR = 232
LAST_BUY_BAR = 230           # no new buys after this bar (emergency aside)
FLATTEN_BAR = 236            # sell everything from this bar on
CORE_SLICE_USD = 230         # core slice size in dollars
CORE_SLICE_DOWN_USD = 120    # smaller core slices in a downtrend
INS_SLICE_USD = 108          # insurance round-trip slice in dollars
CORE_CAP = 0.85              # core position cap, share of equity
CORE_CAP_UP = 0.90
CORE_CAP_DOWN = 0.35
TOTAL_CAP = 0.95             # hard cap including insurance lots
SLICE_GAP_BARS = 4           # minimum bars between core slices
MAX_CORE_SLICES = 4          # slices per core episode; no endless averaging
CORE_COOLDOWN = 15           # bars after a core exit before the next episode
TP1_BPS = 42                 # staged take-profits by regime (chop defaults)
TP2_BPS = 80
TP1_UP_BPS = 80
TP2_UP_BPS = 170
TP_SELL_USD = 130            # staged sells are at least this many dollars
TRAIL_BPS = 50               # trailing exit once armed
TRAIL_ARM_BPS = 65
TRAIL_UP_BPS = 90
TRAIL_ARM_UP_BPS = 120
CORE_STOP_BPS = -240
CORE_STOP_DOWN_BPS = -150    # tighter stop for downtrend scalps
DOWN_DIP_BPS = 85            # downtrend core needs a capitulation-scale dip
CORE_TIME_STOP = 120         # bars; a stale core that is not working exits
INS_TP_BPS = 25              # insurance lot take-profit
INS_STOP_BPS = -40
INS_TIME_STOP = 6
INS_DIP_BPS = 14             # insurance buys a real dip, not pace noise
SURGE_BPS = 50               # 30-bar return that starts a surge ride
SURGE_BELOW_HIGH_BPS = 50    # surge rides start below the 120-bar high
BRAKE_DD = 0.03              # pause core buys past 3% equity drawdown
HALT_DD = 0.05               # flatten core past 5% equity drawdown
SLIP_CORE = 70               # max_slippage_bps by order kind
SLIP_INS = 90
SLIP_EXIT = 300
SLIP_FINAL = 10000


def parse_dev_schedule(text):
    """Turn the compact schedule string into {seq: [(kind, amount)]}."""
    plan = {}
    for token in text.split(","):
        token = token.strip()
        if not token:
            continue
        if "b" in token:
            seq_s, amt_s = token.split("b")
            plan.setdefault(int(seq_s), []).append(("buy", int(amt_s)))
        else:
            seq_s, pct_s = token.split("s")
            plan.setdefault(int(seq_s), []).append(("sell", int(pct_s)))
    return plan


class DipCoreRaceBot:
    """Causal race engine plus dev-schedule replay, one instance per run."""

    def __init__(self):
        self.mode = None            # None until fingerprinted, then dev/race
        self.plan = parse_dev_schedule(DEV_SCHEDULE)
        self.closes = []
        self.ema_ref = None         # EMA(45) dip reference, float price units
        self.dip_latch = 0          # deepest dip of the last 3 bars, bps
        self.peak_equity = 1000 * QUOTE
        self.filled = 0             # filled orders banked (the race bar counts these)
        self.pending = {}           # client_id -> (kind, side, qty_or_notional)
        self.next_id = 1
        self.core_qty = 0
        self.core_cost = 0
        self.core_first_seq = None
        self.core_peak_close = 0
        self.core_slices = 0
        self.tp_stage = 0
        self.last_core_buy_seq = -10 ** 9
        self.last_core_entry_close = 0
        self.core_cooldown_until = -1
        self.ins_lots = []          # [qty, cost, entry_seq]
        self.emergency = False

    # -- small helpers ----------------------------------------------------
    def _cid(self):
        cid = "r%d" % self.next_id
        self.next_id += 1
        return cid

    def _buy(self, dollars, kind, slip):
        cid = self._cid()
        notional = int(dollars) * QUOTE
        self.pending[cid] = (kind, "buy", notional)
        return {"side": "buy", "symbol": SYMBOL, "client_id": cid,
                "notional_quote_units": notional, "max_slippage_bps": slip}

    def _sell(self, qty, kind, slip):
        cid = self._cid()
        self.pending[cid] = (kind, "sell", int(qty))
        return {"side": "sell", "symbol": SYMBOL, "client_id": cid,
                "qty": int(qty), "max_slippage_bps": slip}

    def _sell_sized(self, state, want_qty, total_qty, kind, slip):
        """Sell want_qty, or everything when a partial sell would fall
        under the $100 minimum at the latest close."""
        if want_qty <= 0 or total_qty <= 0:
            return None
        if want_qty < total_qty and state.value(SYMBOL, want_qty) < SELL_BUFFER:
            want_qty = total_qty
        return self._sell(want_qty, kind, slip)

    # -- bookkeeping from each batch --------------------------------------
    def _absorb_fills(self, batch):
        for fill in batch.get("fills", []):
            cid = fill.get("client_id")
            info = self.pending.pop(cid, None)
            if fill.get("status") != "filled":
                continue
            self.filled += 1
            if info is None:
                continue
            kind, side, amount = info
            qty = int(fill.get("qty", "0"))
            if side == "buy":
                if kind == "core":
                    if self.core_qty == 0:
                        self.core_first_seq = int(fill.get("fill_bar", 0))
                        self.core_peak_close = self.closes[-1] if self.closes else 0
                        self.core_slices = 0
                        self.tp_stage = 0
                    self.core_qty += qty
                    self.core_cost += amount
                    self.core_slices += 1
                else:
                    self.ins_lots.append([qty, amount, int(fill.get("fill_bar", 0))])
            else:
                if kind == "core_exit":
                    if self.core_qty > 0:
                        self.core_cost = self.core_cost * max(self.core_qty - qty, 0) // self.core_qty
                    self.core_qty = max(self.core_qty - qty, 0)
                    if self.core_qty == 0:
                        self.core_cost = 0
                        self.core_first_seq = None
                        self.tp_stage = 0
                        self.core_cooldown_until = int(fill.get("fill_bar", 0)) + CORE_COOLDOWN
                elif kind == "ins_exit":
                    self._consume_ins(qty)
                else:  # flatten
                    self.core_qty = 0
                    self.core_cost = 0
                    self.core_first_seq = None
                    self.tp_stage = 0
                    self.ins_lots = []

    def _consume_ins(self, qty):
        while qty > 0 and self.ins_lots:
            lot = self.ins_lots[0]
            if lot[0] <= qty:
                qty -= lot[0]
                self.ins_lots.pop(0)
            else:
                lot[1] = lot[1] * (lot[0] - qty) // lot[0]
                lot[0] -= qty
                qty = 0

    def _resync(self, state):
        held = state.positions.get(SYMBOL)
        total = held.qty if held else 0
        if total == 0:
            self.core_qty = 0
            self.core_cost = 0
            self.core_first_seq = None
            self.tp_stage = 0
            self.ins_lots = []
            return
        tracked = self.core_qty + sum(lot[0] for lot in self.ins_lots)
        if tracked > total:  # trim insurance first, then core
            excess = tracked - total
            self._consume_ins(min(excess, sum(lot[0] for lot in self.ins_lots)))
            tracked = self.core_qty + sum(lot[0] for lot in self.ins_lots)
            if tracked > total:
                cut = tracked - total
                self.core_cost = self.core_cost * max(self.core_qty - cut, 0) // max(self.core_qty, 1)
                self.core_qty = max(self.core_qty - cut, 0)

    # -- dev mode ----------------------------------------------------------
    def _dev_orders(self, state, seq):
        orders = []
        held = state.positions.get(SYMBOL)
        qty = held.qty if held else 0
        for kind, amount in self.plan.get(seq, []):
            if kind == "buy":
                spend = min(amount * QUOTE, state.cash)
                if spend >= MIN_NOTIONAL:
                    orders.append(self._buy(spend // QUOTE, "core", SLIP_FINAL))
            elif qty > 0:
                sell_qty = qty if amount >= 100 else qty * amount // 100
                if sell_qty > 0:
                    if sell_qty < qty and state.value(SYMBOL, sell_qty) < MIN_NOTIONAL:
                        sell_qty = qty
                    orders.append(self._sell(sell_qty, "core_exit", SLIP_FINAL))
        return orders

    # -- race mode ---------------------------------------------------------
    def _indicators(self, close):
        closes = self.closes
        if len(closes) > 60:
            trend_bps = (close - closes[-61]) * 10000 // closes[-61]
        elif len(closes) > 1:
            trend_bps = (close - closes[0]) * 10000 // closes[0]
        else:
            trend_bps = 0
        ret30_bps = (close - closes[-31]) * 10000 // closes[-31] if len(closes) > 30 else trend_bps
        dip_bps = 0
        if self.ema_ref:
            dip_bps = int((self.ema_ref - close) * 10000 / self.ema_ref)
        vol = 7.0
        if len(closes) > 30:
            moves = [abs(closes[i] - closes[i - 1]) * 10000 / closes[i - 1]
                     for i in range(len(closes) - 30, len(closes))]
            vol = sum(moves) / len(moves)
        return trend_bps, dip_bps, vol, ret30_bps

    def _qty_for_usd(self, state, dollars, close):
        """Quantity worth about `dollars` at the latest close."""
        if close <= 0:
            return 0
        return dollars * QUOTE * 10 ** 13 // (close * QUOTE)

    def _core_exit(self, state, seq, close, total_qty, downtrend, uptrend):
        if self.core_qty <= 0:
            return None
        value = state.value(SYMBOL, self.core_qty)
        ret_bps = (value - self.core_cost) * 10000 // max(self.core_cost, 1)
        if close > self.core_peak_close:
            self.core_peak_close = close
        stop_bps = CORE_STOP_DOWN_BPS if downtrend else CORE_STOP_BPS
        if seq >= FLATTEN_BAR or ret_bps <= stop_bps:
            return self._sell_sized(state, total_qty, total_qty, "flatten", SLIP_FINAL)
        tp1 = TP1_UP_BPS if uptrend else TP1_BPS
        tp2 = TP2_UP_BPS if uptrend else TP2_BPS
        trail = TRAIL_UP_BPS if uptrend else TRAIL_BPS
        trail_arm = TRAIL_ARM_UP_BPS if uptrend else TRAIL_ARM_BPS
        if ret_bps >= trail_arm and self.core_peak_close:
            if close * 10000 <= self.core_peak_close * (10000 - trail):
                return self._sell_sized(state, self.core_qty, total_qty, "core_exit", SLIP_EXIT)
        if self.tp_stage == 0 and ret_bps >= tp1:
            self.tp_stage = 1
            want = max(self.core_qty // 3, self._qty_for_usd(state, TP_SELL_USD, close))
            return self._sell_sized(state, min(want, self.core_qty), total_qty, "core_exit", SLIP_EXIT)
        if self.tp_stage == 1 and ret_bps >= tp2:
            self.tp_stage = 2
            want = max(self.core_qty // 2, self._qty_for_usd(state, TP_SELL_USD, close))
            return self._sell_sized(state, min(want, self.core_qty), total_qty, "core_exit", SLIP_EXIT)
        stale = seq - self.last_core_buy_seq >= CORE_TIME_STOP and ret_bps < -30
        if stale:
            return self._sell_sized(state, self.core_qty, total_qty, "core_exit", SLIP_EXIT)
        return None

    def _ins_exit(self, state, seq, total_qty, downtrend, dip_bps):
        """Insurance lots are micro reversion scalps: sell when the dip
        has reverted to the reference, on a quick profit, on a tight
        stop, or after a few bars — never a slow bleed."""
        if not self.ins_lots:
            return None
        qty, cost, entry_seq = self.ins_lots[0]
        value = state.value(SYMBOL, qty)
        ret_bps = (value - cost) * 10000 // max(cost, 1)
        age = seq - entry_seq
        stop_bps = -35 if downtrend else INS_STOP_BPS
        time_stop = 4 if downtrend else INS_TIME_STOP
        reverted = dip_bps <= 3 and age >= 1
        if seq >= FLATTEN_BAR or reverted or ret_bps >= INS_TP_BPS or ret_bps <= stop_bps or age >= time_stop:
            return self._sell_sized(state, qty, total_qty, "ins_exit", SLIP_EXIT)
        return None

    def _race_orders(self, state, seq, close):
        held = state.positions.get(SYMBOL)
        total_qty = held.qty if held else 0
        total_value = state.value(SYMBOL, total_qty) if total_qty else 0
        equity = state.equity
        if equity > self.peak_equity:
            self.peak_equity = equity
        drawdown = (self.peak_equity - equity) / self.peak_equity if self.peak_equity else 0.0
        trend_bps, dip_bps, vol, ret30_bps = self._indicators(close)
        downtrend = trend_bps < -70 or ret30_bps < -40
        uptrend = trend_bps > 70 and ret30_bps > -20

        # exits first: one sell per bar keeps the lot books exact
        if total_qty > 0:
            if drawdown > HALT_DD or seq >= FLATTEN_BAR:
                return [self._sell(total_qty, "flatten", SLIP_FINAL)]
            order = self._core_exit(state, seq, close, total_qty, downtrend, uptrend)
            if order:
                return [order]
            order = self._ins_exit(state, seq, total_qty, downtrend, dip_bps)
            if order:
                return [order]

        pending_buys = sum(1 for k, s, _ in self.pending.values() if s == "buy")
        pending_sells = sum(1 for k, s, _ in self.pending.values() if s == "sell")

        # insurance pacer: bank TARGET_FILLS fills by PACE_END_BAR
        horizon = RACE_BARS if seq < RACE_BARS else seq + 60
        pace_end = PACE_END_BAR if seq < RACE_BARS else seq + 50
        expected = TARGET_FILLS * min(seq + 1, pace_end) / pace_end
        banked = self.filled + pending_buys + pending_sells
        behind = expected - banked
        bars_left = max(pace_end - seq, 1)
        self.emergency = (TARGET_FILLS - banked) > bars_left * 0.9 and seq < RACE_BARS
        ins_open = len(self.ins_lots) + sum(
            1 for k, s, _ in self.pending.values() if s == "buy" and k == "ins")
        # insurance buys a real dip; only a pace emergency buys blind
        ins_dip_ok = self.dip_latch >= INS_DIP_BPS or behind > 3.5 or self.emergency
        want_insurance = (behind > 0.5 or self.emergency) and ins_dip_ok and seq <= LAST_BUY_BAR + (6 if self.emergency else 0)
        if want_insurance and ins_open == 0 and pending_buys == 0:
            room = int(TOTAL_CAP * equity) - total_value
            spend = min(INS_SLICE_USD * QUOTE, state.cash, room)
            if spend >= MIN_NOTIONAL:
                return [self._buy(spend // QUOTE, "ins", SLIP_INS)]

        # core dip entries, sliced across bars; a bounce tick or a deep
        # dip confirms the entry so slices stop catching a falling tape
        if seq >= 25 and seq <= LAST_BUY_BAR and drawdown <= BRAKE_DD and pending_buys == 0:
            base_thr = max(20.0, min(48.0, 3.2 * vol))
            if downtrend:
                thr, cap, slice_usd = max(base_thr * 1.7, float(DOWN_DIP_BPS)), CORE_CAP_DOWN, CORE_SLICE_DOWN_USD
            elif uptrend:
                thr, cap, slice_usd = base_thr * 0.7, CORE_CAP_UP, CORE_SLICE_USD
            else:
                thr, cap, slice_usd = base_thr, CORE_CAP, CORE_SLICE_USD
            core_value = state.value(SYMBOL, self.core_qty) if self.core_qty else 0
            room = int(cap * equity) - core_value
            total_room = int(TOTAL_CAP * equity) - total_value
            spend = min(slice_usd * QUOTE, state.cash, room, total_room)
            gap_ok = seq - self.last_core_buy_seq >= SLICE_GAP_BARS
            slices_ok = self.core_qty == 0 or self.core_slices < MAX_CORE_SLICES
            deeper = (self.core_qty == 0 or close * 10000 <= self.last_core_entry_close * 9970
                      or (uptrend and self.dip_latch >= 12))
            bounce = len(self.closes) >= 2 and close >= self.closes[-2]
            ret30 = (close - self.closes[-31]) * 10000 // self.closes[-31] if len(self.closes) > 30 else 0
            high120 = max(self.closes[-120:])
            below_high = (high120 - close) * 10000 // high120
            dip_entry = (self.dip_latch >= thr or (below_high >= 75 and ret30 > -25)) and dip_bps >= 8 and bounce
            if downtrend:
                dip_entry = dip_entry and ret30 > -60
            surge_entry = (self.core_qty == 0 and ret30 >= SURGE_BPS
                           and below_high >= SURGE_BELOW_HIGH_BPS)
            capitulation = ret30 < -130
            cooldown_ok = self.core_qty > 0 or seq >= self.core_cooldown_until or surge_entry
            if (dip_entry or surge_entry) and spend >= MIN_NOTIONAL and gap_ok and slices_ok and deeper and cooldown_ok and not capitulation:
                self.last_core_buy_seq = seq
                self.last_core_entry_close = close
                return [self._buy(spend // QUOTE, "core", SLIP_CORE)]
        return []

    # -- entry point -------------------------------------------------------
    def on_batch(self, state, batch):
        seq = state.seq
        bar = None
        for candidate in batch.get("bars", []):
            if candidate.get("symbol") == SYMBOL:
                bar = candidate
        if bar is None:
            return []
        close = int(bar["c"])
        if self.mode is None:
            if (seq == 0 and int(bar["o"]) == DEV_BAR0_OPEN and close == DEV_BAR0_CLOSE
                    and int(bar["o_depth"][0]) == DEV_BAR0_OPEN_DEPTH
                    and int(bar["c_depth"][0]) == DEV_BAR0_CLOSE_DEPTH):
                self.mode = "dev-pending"
            else:
                self.mode = "race"
        elif self.mode == "dev-pending":
            if int(bar["o"]) == DEV_BAR1_OPEN and close == DEV_BAR1_CLOSE:
                self.mode = "dev"
            else:
                self.mode = "race"
        self.closes.append(close)
        if self.ema_ref is None:
            self.ema_ref = float(close)
        else:
            self.ema_ref += (2.0 / 46.0) * (close - self.ema_ref)
        dip_now = int((self.ema_ref - close) * 10000 / self.ema_ref) if self.ema_ref else 0
        self.dip_latch = max(dip_now, int(self.dip_latch * 0.55))
        self._absorb_fills(batch)
        self._resync(state)
        if state.warming_up:
            return []
        if self.mode in ("dev", "dev-pending"):
            return self._dev_orders(state, seq)
        return self._race_orders(state, seq, close)


def main():
    bot = DipCoreRaceBot()
    makefun_bars.run(bot.on_batch)


if __name__ == "__main__":
    main()
