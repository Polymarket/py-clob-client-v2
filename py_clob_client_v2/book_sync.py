from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple


class SyncAction(str, Enum):
    BUFFERED = "buffered"
    APPLIED = "applied"
    IGNORED_STALE = "ignored_stale"
    NEEDS_RESYNC = "needs_resync"


class ResyncReason(str, Enum):
    MISSING_SEQUENCE = "missing_sequence"
    SNAPSHOT_LAGGED = "snapshot_lagged"
    SEQUENCE_GAP = "sequence_gap"
    EPOCH_CHANGED = "epoch_changed"


@dataclass
class SyncResult:
    action: SyncAction
    reason: Optional[ResyncReason] = None
    detail: Optional[str] = None


@dataclass
class TokenBook:
    asset_id: str
    bids: Dict[str, str] = field(default_factory=dict)
    asks: Dict[str, str] = field(default_factory=dict)


def _is_zero_size(size: Any) -> bool:
    if size is None or size == "" or size == "0":
        return True
    try:
        return float(size) == 0.0
    except (TypeError, ValueError):
        return False


def _extract_sequence(entries: List[Dict[str, Any]]) -> Tuple[Optional[str], List[int], Optional[ResyncReason], Optional[str]]:
    epoch: Optional[str] = None
    seqs: set[int] = set()
    for entry in entries:
        e = entry.get("epoch")
        seq = entry.get("seq")
        if not e or seq is None or isinstance(seq, bool):
            return None, [], ResyncReason.MISSING_SEQUENCE, "price_change entry missing epoch/seq"
        if epoch is None:
            epoch = str(e)
        elif str(e) != epoch:
            return None, [], ResyncReason.EPOCH_CHANGED, "mixed epochs within price_change message"
        seqs.add(int(seq))
    return epoch, sorted(seqs), None, None


class MarketBookSync:
    """Synchronizes one market's outcome books from WS `book` and `price_change` frames using (epoch, seq).

    Sync rule:
      1. Buffer `price_change` deltas until the initial snapshot arrives.
      2. Apply snapshot (`epoch`, `seq`), drop buffered deltas with `seq <= snapshot.seq`,
         and require the first applied delta to satisfy `seq == snapshot.seq + 1`.
      3. In steady state, require +1 contiguity per market (YES/NO mirror entries in one
         message share the same `seq`), allow equal `seq` on a trade's `book` frame,
         reset on a sequenced `book` frame, and signal `NEEDS_RESYNC` on gap or epoch change.
    """

    def __init__(self, market: str):
        self.market = market
        self.synced = False
        self.epoch: Optional[str] = None
        self.seq: Optional[int] = None
        self.books: Dict[str, TokenBook] = {}
        self._buffer: List[Tuple[str, Dict[str, Any]]] = []

    def reset(self) -> None:
        self.synced = False
        self.epoch = None
        self.seq = None
        self.books.clear()
        self._buffer.clear()

    def get_book(self, asset_id: str) -> Optional[TokenBook]:
        return self.books.get(asset_id)

    def on_book(self, msg: Dict[str, Any]) -> SyncResult:
        epoch = msg.get("epoch")
        seq = msg.get("seq")
        if not epoch or seq is None or isinstance(seq, bool):
            return SyncResult(SyncAction.NEEDS_RESYNC, ResyncReason.MISSING_SEQUENCE, "book frame missing epoch/seq")
        seq_int = int(seq)

        if not self.synced:
            self._replace_book(msg)
            self.epoch = str(epoch)
            self.seq = seq_int
            self.synced = True
            return self._drain_buffer()

        if str(epoch) != self.epoch:
            self._replace_book(msg)
            self.epoch = str(epoch)
            self.seq = seq_int
            return SyncResult(SyncAction.APPLIED)

        assert self.seq is not None
        if seq_int < self.seq:
            return SyncResult(SyncAction.IGNORED_STALE)

        # equal seq is normal for a trade's live book frame; higher seq resets the book
        self._replace_book(msg)
        self.seq = seq_int
        return SyncResult(SyncAction.APPLIED)

    def on_price_change(self, msg: Dict[str, Any]) -> SyncResult:
        changes = msg.get("price_changes") or []
        if not changes:
            return SyncResult(SyncAction.IGNORED_STALE)
        if not self.synced:
            self._buffer.append(("price_change", msg))
            return SyncResult(SyncAction.BUFFERED)
        return self._apply_price_change(changes, replaying=False)

    def _drain_buffer(self) -> SyncResult:
        pending = self._buffer
        self._buffer = []
        for kind, msg in pending:
            if kind == "book":
                res = self.on_book(msg)
            else:
                res = self._apply_price_change(msg.get("price_changes") or [], replaying=True)
            if res.action == SyncAction.NEEDS_RESYNC:
                return res
        return SyncResult(SyncAction.APPLIED)

    def _apply_price_change(self, entries: List[Dict[str, Any]], *, replaying: bool) -> SyncResult:
        epoch, seqs, err_reason, err_detail = _extract_sequence(entries)
        if err_reason is not None or epoch is None or not seqs:
            return SyncResult(SyncAction.NEEDS_RESYNC, err_reason or ResyncReason.MISSING_SEQUENCE, err_detail)

        if epoch != self.epoch:
            return SyncResult(
                SyncAction.NEEDS_RESYNC,
                ResyncReason.EPOCH_CHANGED,
                f"epoch changed from {self.epoch} to {epoch}",
            )

        assert self.seq is not None
        first, last = seqs[0], seqs[-1]
        if replaying and last <= self.seq:
            return SyncResult(SyncAction.IGNORED_STALE)
        if first != self.seq + 1:
            if replaying and first > self.seq + 1:
                return SyncResult(
                    SyncAction.NEEDS_RESYNC,
                    ResyncReason.SNAPSHOT_LAGGED,
                    f"snapshot seq={self.seq} lagged first buffered delta seq={first}",
                )
            return SyncResult(
                SyncAction.NEEDS_RESYNC,
                ResyncReason.SEQUENCE_GAP,
                f"expected seq {self.seq + 1}, got {first}",
            )
        for i in range(1, len(seqs)):
            if seqs[i] != seqs[i - 1] + 1:
                return SyncResult(
                    SyncAction.NEEDS_RESYNC,
                    ResyncReason.SEQUENCE_GAP,
                    f"non-contiguous seqs within message: {seqs[i - 1]} -> {seqs[i]}",
                )

        for entry in entries:
            asset_id = str(entry["asset_id"])
            tb = self._ensure_book(asset_id)
            side = str(entry.get("side", "")).upper()
            levels = tb.asks if side == "SELL" else tb.bids
            price = str(entry["price"])
            size = entry.get("size")
            if _is_zero_size(size):
                levels.pop(price, None)
            else:
                levels[price] = str(size)

        self.seq = last
        return SyncResult(SyncAction.APPLIED)

    def _replace_book(self, msg: Dict[str, Any]) -> None:
        asset_id = str(msg["asset_id"])
        tb = self._ensure_book(asset_id)
        tb.bids.clear()
        tb.asks.clear()
        for level in msg.get("bids") or []:
            if not _is_zero_size(level.get("size")):
                tb.bids[str(level["price"])] = str(level["size"])
        for level in msg.get("asks") or []:
            if not _is_zero_size(level.get("size")):
                tb.asks[str(level["price"])] = str(level["size"])

    def _ensure_book(self, asset_id: str) -> TokenBook:
        tb = self.books.get(asset_id)
        if tb is None:
            tb = TokenBook(asset_id=asset_id)
            self.books[asset_id] = tb
        return tb
