// Formal Quint state-machine model for `aq_engine_slice` v4 durable send queue,
// turns, journal, pre-exec compensation, crash/restart reconciliation, and SSE ordering.
// Bounded model simulation and named model tests check these abstract properties.
// This is not exhaustive proof of the daemon or a model of SQLite I/O/legacy migration.
// The separate aq_engine_queue_replay module below exports a deterministic executable subset;
// Python replays those observed model actions and checks projected state at each transition.
module aq_engine_queue {
  type QueueItem = {
    id: int, agent: str, source_id: str, status: str, retry_count: int,
    retry_cleared: bool, was_paused: bool, was_resumed: bool, ran_without_resume: bool,
  }
  type Turn = { id: int, agent: str, source_id: str, queue_item_id: int, state: str }
  type JournalEvent = { seq: int, kind: str, item_id: int, agent: str }
  type CompensateRec = { qid: int, tid: int, agent: str, source_id: str, retryable: bool }
  type State = {
    queue: int -> QueueItem, turns: int -> Turn, journal: List[JournalEvent],
    live_sse_sent: List[int], retry_timers: Set[int], pending_compensate: int -> CompensateRec,
    next_qid: int, next_tid: int, daemon_crashed: bool, last_http_status: int,
    last_compensation_pending: bool, last_duplicate_pending: bool,
  }

  pure val AGENTS: Set[str] = Set("a1", "a2")
  pure val SOURCES: Set[str] = Set("s1", "s2", "s3", "s4")
  pure val Q_STATUSES: Set[str] = Set("queued", "running", "completed", "failed", "unknown_outcome", "cancelled", "paused")
  pure val T_STATES: Set[str] = Set("starting", "running", "completed", "failed", "unknown_outcome")
  pure val NO_TIMER_STATUSES: Set[str] = Set("unknown_outcome", "completed", "cancelled", "failed", "paused")
  pure val MAX_RETRIES: int = 2
  pure val MAX_ITEMS: int = 8
  var s: State

  pure def remove_turn(m: int -> Turn, tid: int): int -> Turn =
    m.keys().exclude(Set(tid)).mapBy(k => m.get(k))
  pure def remove_comp(m: int -> CompensateRec, tid: int): int -> CompensateRec =
    m.keys().exclude(Set(tid)).mapBy(k => m.get(k))
  pure def append_event(x: State, kind: str, item_id: int, ag: str, deliver_live: bool): State = {
    val seq = x.journal.length() + 1
    { ...x, journal: x.journal.append({ seq: seq, kind: kind, item_id: item_id, agent: ag }),
      live_sse_sent: if (deliver_live) x.live_sse_sent.append(seq) else x.live_sse_sent }
  }
  pure def has_pending_comp_for_source(x: State, ag: str, src: str): bool =
    x.pending_compensate.keys().exists(tid =>
      x.pending_compensate.get(tid).agent == ag and x.pending_compensate.get(tid).source_id == src) or
      x.turns.keys().exists(tid =>
        x.turns.get(tid).agent == ag and x.turns.get(tid).source_id == src and x.turns.get(tid).state == "starting")
  pure def has_pending_comp_for_qid(x: State, qid: int): bool =
    qid > 0 and x.pending_compensate.keys().exists(tid => x.pending_compensate.get(tid).qid == qid)
  pure def has_source_id(x: State, ag: str, src: str): bool =
    x.queue.keys().exists(id => x.queue.get(id).agent == ag and x.queue.get(id).source_id == src) or
      x.turns.keys().exists(tid => x.turns.get(tid).agent == ag and x.turns.get(tid).source_id == src)
  pure def agent_active_turns(x: State, ag: str): Set[int] =
    x.turns.keys().filter(tid => x.turns.get(tid).agent == ag and Set("starting", "running").contains(x.turns.get(tid).state))
  pure def agent_has_active_turn(x: State, ag: str): bool =
    agent_active_turns(x, ag).size() > 0 or x.pending_compensate.keys().exists(tid => x.pending_compensate.get(tid).agent == ag)
  pure def agent_has_paused(x: State, ag: str): bool =
    x.queue.keys().exists(qid => x.queue.get(qid).agent == ag and x.queue.get(qid).status == "paused")
  pure def next_runnable_qid(x: State, ag: str): int =
    x.queue.keys().filter(qid => x.queue.get(qid).agent == ag and x.queue.get(qid).status == "queued")
      .fold(0, (best, id) => if (best == 0 or id < best) id else best)
  pure def mark_q_cleared(qm: int -> QueueItem, qid: int, st: str): int -> QueueItem =
    if (qid > 0 and qm.keys().contains(qid)) qm.set(qid, { ...qm.get(qid), status: st, retry_cleared: true }) else qm

  pure def insert_queued_item(x: State, ag: str, src: str): State = {
    val qid = x.next_qid
    val qitem: QueueItem = { id: qid, agent: ag, source_id: src, status: "queued", retry_count: 0,
      retry_cleared: true, was_paused: false, was_resumed: false, ran_without_resume: false }
    append_event({ ...x, queue: x.queue.put(qid, qitem), next_qid: qid + 1,
      last_http_status: 200, last_duplicate_pending: false, last_compensation_pending: false }, "queue_enqueued", qid, ag, true)
  }
  pure def start_queued_item(x: State, qid: int): State = {
    val q = x.queue.get(qid)
    val tid = x.next_tid
    val q2: QueueItem = { ...q, status: "running", retry_cleared: true,
      ran_without_resume: q.ran_without_resume or (q.was_paused and not(q.was_resumed)) }
    val t: Turn = { id: tid, agent: q.agent, source_id: q.source_id, queue_item_id: qid, state: "running" }
    append_event({ ...x, queue: x.queue.set(qid, q2), turns: x.turns.put(tid, t),
      next_tid: tid + 1, retry_timers: x.retry_timers.exclude(Set(qid)),
      last_compensation_pending: false }, "turn_started", qid, q.agent, true)
  }
  pure def drain_agent_if_idle(x: State, ag: str): State =
    if (agent_has_active_turn(x, ag) or agent_has_paused(x, ag)) x else {
      val hd = next_runnable_qid(x, ag)
      if (hd == 0 or x.retry_timers.contains(hd)) x else start_queued_item(x, hd)
    }
  pure def pause_agent_queued_items(x: State, ag: str, deliver_live: bool): State =
    range(1, x.next_qid).foldl(x, (acc, qid) =>
      if (acc.queue.keys().contains(qid) and acc.queue.get(qid).agent == ag and acc.queue.get(qid).status == "queued") {
        val q2: QueueItem = { ...acc.queue.get(qid), status: "paused", was_paused: true, was_resumed: false }
        append_event({ ...acc, queue: acc.queue.set(qid, q2), retry_timers: acc.retry_timers.exclude(Set(qid)) }, "queue_paused", qid, ag, deliver_live)
      } else acc
    )
  pure def apply_pre_exec_refusal(x: State, qid: int, retryable: bool): State = {
    val q = x.queue.get(qid)
    if (retryable and q.retry_count < MAX_RETRIES) {
      val q2: QueueItem = { ...q, status: "queued", retry_count: q.retry_count + 1, retry_cleared: false }
      append_event({ ...x, queue: x.queue.set(qid, q2), retry_timers: x.retry_timers.union(Set(qid)),
        last_compensation_pending: false }, "queue_retry_scheduled", qid, q.agent, true)
    } else {
      val q2: QueueItem = { ...q, status: "failed", retry_cleared: true }
      append_event({ ...x, queue: x.queue.set(qid, q2), retry_timers: x.retry_timers.exclude(Set(qid)),
        last_compensation_pending: false }, "queue_failed", qid, q.agent, true)
    }
  }
  pure def enter_pending_compensate(x: State, qid: int, retryable: bool): State = {
    val q = x.queue.get(qid)
    val tid = x.next_tid
    val t: Turn = { id: tid, agent: q.agent, source_id: q.source_id, queue_item_id: qid, state: "starting" }
    val rec: CompensateRec = { qid: qid, tid: tid, agent: q.agent, source_id: q.source_id, retryable: retryable }
    val add_timer = retryable and q.retry_count < MAX_RETRIES
    { ...x, queue: x.queue.set(qid, { ...q, status: "running" }), turns: x.turns.put(tid, t),
      next_tid: tid + 1, pending_compensate: x.pending_compensate.put(tid, rec),
      retry_timers: if (add_timer) x.retry_timers.union(Set(qid)) else x.retry_timers.exclude(Set(qid)),
      last_http_status: 200, last_duplicate_pending: false, last_compensation_pending: true }
  }
  pure def enter_direct_pending_compensate(x: State, ag: str, src: str): State = {
    val tid = x.next_tid
    val t: Turn = { id: tid, agent: ag, source_id: src, queue_item_id: 0, state: "starting" }
    val rec: CompensateRec = { qid: 0, tid: tid, agent: ag, source_id: src, retryable: false }
    { ...x, turns: x.turns.put(tid, t), next_tid: tid + 1,
      pending_compensate: x.pending_compensate.put(tid, rec),
      last_http_status: 400, last_duplicate_pending: false, last_compensation_pending: true }
  }
  pure def replay_missing_sse(x: State): State =
    range(x.live_sse_sent.length() + 1, x.journal.length() + 1).foldl(x, (acc, seq) =>
      { ...acc, live_sse_sent: acc.live_sse_sent.append(seq) }
    )
  pure def last_event_seq(j: List[JournalEvent], qid: int, kind: str): int =
    j.foldl(0, (best, ev) => if (ev.item_id == qid and ev.kind == kind) ev.seq else best)
  pure def first_event_seq(j: List[JournalEvent], qid: int, kind: str): int =
    j.foldl(0, (best, ev) => if (best == 0 and ev.item_id == qid and ev.kind == kind) ev.seq else best)
  pure def has_item_event(j: List[JournalEvent], qid: int, ag: str, kind: str): bool =
    j.indices().exists(i => j[i].item_id == qid and j[i].agent == ag and j[i].kind == kind)

  action init = s' = {
    queue: Map(), turns: Map(), journal: List(), live_sse_sent: List(),
    retry_timers: Set(), pending_compensate: Map(), next_qid: 1, next_tid: 1,
    daemon_crashed: false, last_http_status: 200,
    last_compensation_pending: false, last_duplicate_pending: false,
  }

  action start_direct_turn(ag: str, src: str): bool = all {
    not(s.daemon_crashed), AGENTS.contains(ag), SOURCES.contains(src),
    if (has_pending_comp_for_source(s, ag, src)) {
      s' = { ...s, last_http_status: 503, last_duplicate_pending: true, last_compensation_pending: true }
    } else if (has_source_id(s, ag, src)) {
      s' = { ...s, last_http_status: 200, last_duplicate_pending: false, last_compensation_pending: false }
    } else all {
      not(agent_has_active_turn(s, ag)), s.next_tid <= MAX_ITEMS * 2,
      { val tid = s.next_tid
        val t: Turn = { id: tid, agent: ag, source_id: src, queue_item_id: 0, state: "running" }
        s' = append_event({ ...s, turns: s.turns.put(tid, t), next_tid: tid + 1,
          last_http_status: 200, last_duplicate_pending: false, last_compensation_pending: false }, "turn_started", 0, ag, true) }
    }
  }

  action direct_turn_compensate_fail(ag: str, src: str): bool = all {
    not(s.daemon_crashed), AGENTS.contains(ag), SOURCES.contains(src),
    not(has_source_id(s, ag, src)), not(agent_has_active_turn(s, ag)),
    s.next_tid <= MAX_ITEMS * 2,
    s' = enter_direct_pending_compensate(s, ag, src),
  }

  action enqueue(ag: str, src: str): bool = all {
    not(s.daemon_crashed), AGENTS.contains(ag), SOURCES.contains(src),
    if (has_pending_comp_for_source(s, ag, src)) {
      s' = { ...s, last_http_status: 503, last_duplicate_pending: true, last_compensation_pending: true }
    } else if (has_source_id(s, ag, src)) {
      s' = { ...s, last_http_status: 200, last_duplicate_pending: false, last_compensation_pending: false }
    } else all { s.next_qid <= MAX_ITEMS, s' = drain_agent_if_idle(insert_queued_item(s, ag, src), ag) }
  }

  action enqueue_with_pre_exec_refusal(ag: str, src: str, retryable: bool): bool = all {
    not(s.daemon_crashed), AGENTS.contains(ag), SOURCES.contains(src),
    not(has_source_id(s, ag, src)), s.next_qid <= MAX_ITEMS,
    not(agent_has_active_turn(s, ag)), not(agent_has_paused(s, ag)), next_runnable_qid(s, ag) == 0,
    s' = apply_pre_exec_refusal(insert_queued_item(s, ag, src), s.next_qid, retryable),
  }

  action pre_exec_refusal(qid: int, retryable: bool): bool = all {
    not(s.daemon_crashed), s.queue.keys().contains(qid),
    { val q = s.queue.get(qid)
      all { q.status == "queued", not(agent_has_active_turn(s, q.agent)),
        not(agent_has_paused(s, q.agent)), next_runnable_qid(s, q.agent) == qid,
        s' = apply_pre_exec_refusal(s, qid, retryable) } }
  }

  action transient_compensate_fail(qid: int, retryable: bool): bool = all {
    not(s.daemon_crashed), s.queue.keys().contains(qid), s.next_tid <= MAX_ITEMS * 2,
    { val q = s.queue.get(qid)
      all { q.status == "queued", not(agent_has_active_turn(s, q.agent)),
        not(agent_has_paused(s, q.agent)), next_runnable_qid(s, q.agent) == qid,
        s' = enter_pending_compensate(s, qid, retryable) } }
  }

  action enqueue_with_compensate_fail(ag: str, src: str, retryable: bool): bool = all {
    not(s.daemon_crashed), AGENTS.contains(ag), SOURCES.contains(src),
    not(has_source_id(s, ag, src)), s.next_qid <= MAX_ITEMS, s.next_tid <= MAX_ITEMS * 2,
    not(agent_has_active_turn(s, ag)), not(agent_has_paused(s, ag)), next_runnable_qid(s, ag) == 0,
    s' = enter_pending_compensate(insert_queued_item(s, ag, src), s.next_qid, retryable),
  }

  action compensate_retry_succeed(tid: int): bool = all {
    not(s.daemon_crashed), s.pending_compensate.keys().contains(tid),
    { val rec = s.pending_compensate.get(tid)
      if (rec.qid > 0 and s.queue.keys().contains(rec.qid)) {
        val x1 = { ...s, turns: remove_turn(s.turns, rec.tid), pending_compensate: remove_comp(s.pending_compensate, tid),
          queue: s.queue.set(rec.qid, { ...s.queue.get(rec.qid), status: "queued" }),
          last_compensation_pending: false }
        s' = apply_pre_exec_refusal(x1, rec.qid, rec.retryable)
      } else {
        s' = { ...s, turns: remove_turn(s.turns, rec.tid), pending_compensate: remove_comp(s.pending_compensate, tid),
          last_compensation_pending: false }
      } }
  }

  action retry_fire_start(qid: int): bool = all {
    not(s.daemon_crashed), s.retry_timers.contains(qid), s.queue.keys().contains(qid),
    { val q = s.queue.get(qid)
      all { q.status == "queued", not(agent_has_active_turn(s, q.agent)),
        not(agent_has_paused(s, q.agent)), next_runnable_qid(s, q.agent) == qid,
        s' = start_queued_item(s, qid) } }
  }

  action turn_complete(tid: int): bool = all {
    not(s.daemon_crashed), s.turns.keys().contains(tid), s.turns.get(tid).state == "running",
    { val t = s.turns.get(tid)
      val x1 = { ...s, turns: s.turns.set(tid, { ...t, state: "completed" }),
        queue: mark_q_cleared(s.queue, t.queue_item_id, "completed"),
        retry_timers: if (t.queue_item_id > 0) s.retry_timers.exclude(Set(t.queue_item_id)) else s.retry_timers }
      s' = drain_agent_if_idle(append_event(x1, "turn_finished", t.queue_item_id, t.agent, true), t.agent) }
  }

  action crash_or_kill(tid: int): bool = all {
    not(s.daemon_crashed), s.turns.keys().contains(tid), Set("starting", "running").contains(s.turns.get(tid).state),
    { val t = s.turns.get(tid)
      val comp_upd = if (s.pending_compensate.keys().contains(tid))
        remove_comp(s.pending_compensate, tid) else s.pending_compensate
      val x1 = { ...s, turns: s.turns.set(tid, { ...t, state: "unknown_outcome" }),
        queue: mark_q_cleared(s.queue, t.queue_item_id, "unknown_outcome"), pending_compensate: comp_upd,
        retry_timers: if (t.queue_item_id > 0) s.retry_timers.exclude(Set(t.queue_item_id)) else s.retry_timers }
      s' = pause_agent_queued_items(append_event(x1, "turn_finished", t.queue_item_id, t.agent, true), t.agent, true) }
  }

  action daemon_crash: bool = all {
    not(s.daemon_crashed),
    s' = { ...s, daemon_crashed: true, retry_timers: Set(), pending_compensate: Map() },
  }

  action restart_daemon: bool = {
    val rec_turns = range(1, s.next_tid).foldl(s, (acc, tid) =>
      if (acc.turns.keys().contains(tid) and Set("starting", "running").contains(acc.turns.get(tid).state)) {
        val t = acc.turns.get(tid)
        append_event({ ...acc, turns: acc.turns.set(tid, { ...t, state: "unknown_outcome" }),
          queue: mark_q_cleared(acc.queue, t.queue_item_id, "unknown_outcome") }, "turn_finished", t.queue_item_id, t.agent, false)
      } else acc
    )
    val crashed_ags = s.turns.keys().filter(tid => Set("starting", "running").contains(s.turns.get(tid).state)).map(tid => s.turns.get(tid).agent)
    val after_pause = AGENTS.fold(rec_turns, (acc, ag) => if (crashed_ags.contains(ag)) pause_agent_queued_items(acc, ag, false) else acc)
    val hydrated = after_pause.queue.keys().filter(qid => after_pause.queue.get(qid).status == "queued" and after_pause.queue.get(qid).retry_count > 0)
    s' = replay_missing_sse({ ...after_pause, daemon_crashed: false, pending_compensate: Map(), retry_timers: hydrated, last_compensation_pending: false })
  }

  action cancel_item(ag: str, qid: int): bool = all {
    not(s.daemon_crashed), AGENTS.contains(ag), s.queue.keys().contains(qid),
    { val q = s.queue.get(qid)
      if (q.agent != ag) { s' = { ...s, last_http_status: 404, last_duplicate_pending: false } }
      else if (not(Set("queued", "paused").contains(q.status))) { s' = { ...s, last_http_status: 409, last_duplicate_pending: false } }
      else { s' = append_event({ ...s, queue: mark_q_cleared(s.queue, qid, "cancelled"),
        retry_timers: s.retry_timers.exclude(Set(qid)), last_http_status: 200, last_duplicate_pending: false }, "queue_cancelled", qid, ag, true) } }
  }

  pure def resume_items(x: State, ag: str): State =
    range(1, x.next_qid).foldl({ ...x, last_http_status: 200, last_duplicate_pending: false, last_compensation_pending: false }, (acc, qid) =>
        if (acc.queue.keys().contains(qid) and acc.queue.get(qid).agent == ag and acc.queue.get(qid).status == "paused") {
          val q2: QueueItem = { ...acc.queue.get(qid), status: "queued", retry_count: 0, retry_cleared: true, was_resumed: true }
          append_event({ ...acc, queue: acc.queue.set(qid, q2), retry_timers: acc.retry_timers.exclude(Set(qid)) }, "queue_resumed", qid, ag, true)
        } else acc)

  action resume_queue(ag: str): bool = all {
    not(s.daemon_crashed), AGENTS.contains(ag),
    s' = drain_agent_if_idle(resume_items(s, ag), ag),
  }

  // Resume can commit an intent but encounter a pre-exec refusal whose
  // compensation is not yet possible. Return the authoritative running row.
  action resume_with_compensate_fail(ag: str, retryable: bool): bool = all {
    not(s.daemon_crashed), AGENTS.contains(ag), not(agent_has_active_turn(s, ag)),
    agent_has_paused(s, ag), s.next_tid <= MAX_ITEMS * 2,
    { val resumed = resume_items(s, ag)
      val resume_qid = next_runnable_qid(resumed, ag)
      all { resume_qid > 0, not(resumed.retry_timers.contains(resume_qid)),
        s' = enter_pending_compensate(resumed, resume_qid, retryable) } },
  }

  action step = any {
    { nondet ag = AGENTS.oneOf(); nondet src = SOURCES.oneOf(); start_direct_turn(ag, src) },
    { nondet ag = AGENTS.oneOf(); nondet src = SOURCES.oneOf(); direct_turn_compensate_fail(ag, src) },
    { nondet ag = AGENTS.oneOf(); nondet src = SOURCES.oneOf(); enqueue(ag, src) },
    { nondet ag = AGENTS.oneOf(); nondet src = SOURCES.oneOf(); nondet r = Set(true, false).oneOf(); enqueue_with_pre_exec_refusal(ag, src, r) },
    { nondet ag = AGENTS.oneOf(); nondet src = SOURCES.oneOf(); nondet r = Set(true, false).oneOf(); enqueue_with_compensate_fail(ag, src, r) },
    { nondet qid = s.queue.keys().oneOf(); nondet r = Set(true, false).oneOf(); pre_exec_refusal(qid, r) },
    { nondet qid = s.queue.keys().oneOf(); nondet r = Set(true, false).oneOf(); transient_compensate_fail(qid, r) },
    { nondet tid = s.pending_compensate.keys().oneOf(); compensate_retry_succeed(tid) },
    { nondet qid = s.retry_timers.oneOf(); retry_fire_start(qid) },
    { nondet tid = s.turns.keys().oneOf(); turn_complete(tid) },
    { nondet tid = s.turns.keys().oneOf(); crash_or_kill(tid) },
    daemon_crash,
    restart_daemon,
    { nondet ag = AGENTS.oneOf(); nondet qid = s.queue.keys().oneOf(); cancel_item(ag, qid) },
    { nondet ag = AGENTS.oneOf(); resume_queue(ag) },
    { nondet ag = AGENTS.oneOf(); nondet r = Set(true, false).oneOf(); resume_with_compensate_fail(ag, r) },
  }

  // --- Verified Invariants ---

  val inv_no_duplicate_source_id = and {
    s.queue.keys().forall(i => s.queue.keys().forall(j =>
      i == j or s.queue.get(i).agent != s.queue.get(j).agent or s.queue.get(i).source_id != s.queue.get(j).source_id)),
    s.turns.keys().forall(i => s.turns.keys().forall(j =>
      i == j or s.turns.get(i).agent != s.turns.get(j).agent or s.turns.get(i).source_id != s.turns.get(j).source_id)),
    s.turns.keys().forall(tid => {
      val t = s.turns.get(tid)
      if (t.queue_item_id == 0)
        s.queue.keys().forall(qid => s.queue.get(qid).agent != t.agent or s.queue.get(qid).source_id != t.source_id)
      else
        s.queue.keys().contains(t.queue_item_id) and s.queue.get(t.queue_item_id).agent == t.agent and s.queue.get(t.queue_item_id).source_id == t.source_id
    }),
  }

  pure def turn_queue_status(t: Turn): str =
    if (t.state == "starting" or t.state == "running") "running" else t.state

  val inv_single_active_turn_per_agent = and {
    AGENTS.forall(ag => and {
      agent_active_turns(s, ag).size() <= 1,
      s.queue.keys().filter(qid => s.queue.get(qid).agent == ag and s.queue.get(qid).status == "running").size() <= 1,
    }),
    // Every linked turn has a compatible queue lifecycle; running/completed queued work
    // must have a matching turn. Pre-exec refusal may legitimately fail without one.
    s.turns.keys().forall(tid => {
      val t = s.turns.get(tid)
      t.queue_item_id == 0 or (s.queue.keys().contains(t.queue_item_id) and
        s.queue.get(t.queue_item_id).status == turn_queue_status(t))
    }),
    s.queue.keys().forall(qid => {
      val q = s.queue.get(qid)
      val linked = s.turns.keys().filter(tid => s.turns.get(tid).queue_item_id == qid)
      linked.size() <= 1 and
        (not(Set("running", "completed", "unknown_outcome").contains(q.status)) or linked.size() == 1)
    }),
  }

  val inv_journal_strictly_monotonic = s.journal.indices().forall(i => s.journal[i].seq == i + 1)

  val inv_live_sse_ordered_and_complete = and {
    s.live_sse_sent.indices().forall(i => s.live_sse_sent[i] == i + 1),
    s.live_sse_sent.length() <= s.journal.length(),
    s.daemon_crashed or s.live_sse_sent.length() == s.journal.length(),
    s.queue.keys().forall(qid => {
      val enq_seq = first_event_seq(s.journal, qid, "queue_enqueued")
      val ts = first_event_seq(s.journal, qid, "turn_started")
      ts == 0 or (enq_seq > 0 and enq_seq < ts)
    }),
  }

  val inv_no_retry_on_unknown_or_terminal = s.retry_timers.forall(qid =>
    s.queue.keys().contains(qid) and not(NO_TIMER_STATUSES.contains(s.queue.get(qid).status)) and
      (s.queue.get(qid).status == "queued" or has_pending_comp_for_qid(s, qid))
  )

  val inv_paused_never_auto_runs = s.queue.keys().forall(qid => {
    val q = s.queue.get(qid)
    and {
      not(q.ran_without_resume),
      q.status != "paused" or s.turns.keys().forall(tid =>
        s.turns.get(tid).queue_item_id != qid or not(Set("starting", "running").contains(s.turns.get(tid).state))),
      q.status != "running" or {
        val lp = last_event_seq(s.journal, qid, "queue_paused")
        val lr = last_event_seq(s.journal, qid, "queue_resumed")
        lp == 0 or lr > lp
      },
    }
  })

  val inv_compensate_state_consistent = and {
    not(s.last_duplicate_pending) or s.last_http_status == 503,
    s.pending_compensate.keys().forall(tid => {
      val rec = s.pending_compensate.get(tid)
      and {
        s.turns.keys().contains(tid),
        rec.tid == tid, s.turns.get(tid).state == "starting",
        s.turns.get(tid).agent == rec.agent, s.turns.get(tid).source_id == rec.source_id,
        s.turns.get(tid).queue_item_id == rec.qid,
        rec.qid == 0 or (s.queue.keys().contains(rec.qid) and s.queue.get(rec.qid).status == "running"),
      }
    }),
    s.daemon_crashed or s.turns.keys().forall(tid =>
      s.turns.get(tid).state != "starting" or s.pending_compensate.keys().contains(tid)),
  }

  val inv_db_matches_journal_transitions = and {
    s.queue.keys().forall(qid => {
      val q = s.queue.get(qid)
      and {
        Q_STATUSES.contains(q.status),
        has_item_event(s.journal, qid, q.agent, "queue_enqueued"),
        q.status != "paused" or (has_item_event(s.journal, qid, q.agent, "queue_paused") and
          last_event_seq(s.journal, qid, "queue_paused") > last_event_seq(s.journal, qid, "queue_resumed")),
        not(q.was_resumed) or has_item_event(s.journal, qid, q.agent, "queue_resumed"),
        q.retry_count == 0 or has_item_event(s.journal, qid, q.agent, "queue_retry_scheduled"),
        q.status != "failed" or has_item_event(s.journal, qid, q.agent, "queue_failed"),
        q.status != "cancelled" or has_item_event(s.journal, qid, q.agent, "queue_cancelled"),
      }
    }),
    s.turns.keys().forall(tid => {
      val t = s.turns.get(tid)
      and {
        T_STATES.contains(t.state),
        t.state != "running" or has_item_event(s.journal, t.queue_item_id, t.agent, "turn_started"),
        not(Set("completed", "failed", "unknown_outcome").contains(t.state)) or
          has_item_event(s.journal, t.queue_item_id, t.agent, "turn_finished"),
      }
    }),
  }

  val all_invariants = and {
    inv_no_duplicate_source_id, inv_single_active_turn_per_agent, inv_journal_strictly_monotonic,
    inv_live_sse_ordered_and_complete, inv_no_retry_on_unknown_or_terminal,
    inv_paused_never_auto_runs, inv_compensate_state_consistent, inv_db_matches_journal_transitions,
  }

  // --- Named Deterministic Trace Tests ---

  run test_enqueue_dedup_and_sse_order =
    init.then(start_direct_turn("a1", "s1")).then(enqueue("a1", "s1"))
      .then(enqueue("a1", "s2")).then(enqueue("a1", "s2")).then(enqueue("a2", "s1"))
      .then(turn_complete(1)).then(turn_complete(3)).then(turn_complete(2))
      .expect(s.queue.keys().size() == 2 and s.queue.get(1).status == "completed" and s.queue.get(2).status == "completed"
        and first_event_seq(s.journal, 2, "turn_started") == first_event_seq(s.journal, 2, "queue_enqueued") + 1
        and all_invariants)

  run test_pre_exec_retry_exhaust_and_fail =
    init.then(enqueue_with_pre_exec_refusal("a1", "s1", true))
      .expect(s.queue.get(1).retry_count == 1 and s.retry_timers.contains(1))
      .then(pre_exec_refusal(1, true)).expect(s.queue.get(1).retry_count == 2 and s.retry_timers.contains(1))
      .then(pre_exec_refusal(1, true))
      .expect(s.queue.get(1).status == "failed" and not(s.retry_timers.contains(1))
        and has_item_event(s.journal, 1, "a1", "queue_failed") and all_invariants)

  run test_transient_compensate_and_recovery =
    init.then(enqueue_with_compensate_fail("a1", "s1", true))
      .expect(s.pending_compensate.keys().contains(1) and s.queue.get(1).status == "running" and s.last_compensation_pending)
      // R1-07: duplicate source_id during pending compensate MUST return 503, NEVER 200!
      .then(enqueue("a1", "s1")).expect(s.last_http_status == 503 and s.last_compensation_pending)
      .then(start_direct_turn("a1", "s1")).expect(s.last_http_status == 503 and s.last_compensation_pending)
      // Direct turn pending compensation: duplicate /turns and /queue both return 503 until rolled back!
      .then(direct_turn_compensate_fail("a2", "s3"))
      .expect(s.pending_compensate.keys().contains(2) and s.turns.get(2).state == "starting" and s.last_http_status == 400)
      .then(start_direct_turn("a2", "s3")).expect(s.last_http_status == 503)
      .then(enqueue("a2", "s3")).expect(s.last_http_status == 503)
      .then(compensate_retry_succeed(2))
      .expect(not(s.pending_compensate.keys().contains(2)) and not(s.turns.keys().contains(2)))
      .then(start_direct_turn("a2", "s3"))
      .expect(s.last_http_status == 200 and s.turns.get(3).state == "running")
      .then(turn_complete(3))
      .then(enqueue("a1", "s2")).expect(s.queue.get(2).status == "queued")
      .then(compensate_retry_succeed(1))
      .expect(not(s.pending_compensate.keys().contains(1)) and s.queue.get(1).status == "queued" and s.retry_timers.contains(1))
      .then(retry_fire_start(1)).then(turn_complete(4))
      .expect(s.queue.get(1).status == "completed" and s.queue.get(1).retry_cleared
        and s.queue.get(2).status == "running" and all_invariants)

  run test_crash_pause_restart_and_resume =
    init.then(enqueue("a1", "s1")).then(enqueue("a1", "s2"))
      .then(crash_or_kill(1)).then(restart_daemon)
      .expect(s.queue.get(1).status == "unknown_outcome" and s.queue.get(2).status == "paused" and all_invariants)
      .then(resume_queue("a1")).then(turn_complete(2))
      .expect(s.queue.get(2).status == "completed" and s.queue.get(2).was_resumed and all_invariants)
      .then(enqueue("a2", "s1")).then(enqueue("a2", "s2")).then(crash_or_kill(3))
      .then(resume_with_compensate_fail("a2", false))
      .expect(s.last_http_status == 200 and s.last_compensation_pending and s.queue.get(4).status == "running"
        and s.pending_compensate.get(4).qid == 4 and all_invariants)
      .then(compensate_retry_succeed(4))
      .expect(s.queue.get(4).status == "failed" and all_invariants)

  run test_cancel_ownership_preserves_timers =
    init.then(enqueue_with_pre_exec_refusal("a1", "s1", true)).then(enqueue("a2", "s1"))
      .expect(s.retry_timers.contains(1))
      .then(cancel_item("a2", 1)).expect(s.last_http_status == 404 and s.retry_timers.contains(1))
      .then(cancel_item("a2", 2)).expect(s.last_http_status == 409 and s.retry_timers.contains(1))
      .then(cancel_item("a1", 1))
      .expect(s.last_http_status == 200 and s.queue.get(1).status == "cancelled" and not(s.retry_timers.contains(1)))
      .then(cancel_item("a1", 1)).expect(s.last_http_status == 409 and all_invariants)

  run test_daemon_sigkill_reconcile_starting =
    init.then(enqueue_with_compensate_fail("a1", "s1", true)).then(enqueue("a1", "s2"))
      .then(daemon_crash).then(restart_daemon)
      .expect(s.turns.get(1).state == "unknown_outcome" and s.queue.get(1).status == "unknown_outcome"
        and s.queue.get(2).status == "paused" and s.retry_timers.size() == 0
        and s.pending_compensate.keys().size() == 0 and all_invariants)
}

// Executable conformance subset. This module imports the *same* transition/invariant
// definitions, and adds only an observation cursor + action parameters to its ITF trace.
// The driver's real daemon operations are derived from these exported action records;
// expected queue/turn/journal state comes from Quint rather than a Python mirror.
// Transient SQLite I/O failure and legacy migration remain separately scoped model/unit
// or black-box scenarios; this trace does not claim to exercise them.
module aq_engine_queue_replay {
  import aq_engine_queue.*

  type ReplayAction = { kind: str, agent: str, source_id: str, qid: int, tid: int }
  var replay_index: int
  var replay_action: ReplayAction

  pure def observed(kind: str, ag: str, src: str, qid: int, tid: int): ReplayAction =
    { kind: kind, agent: ag, source_id: src, qid: qid, tid: tid }

  action replay_init = all {
    init,
    replay_index' = 0,
    replay_action' = observed("init", "", "", 0, 0),
  }

  action replay_step = all {
    replay_index' = replay_index + 1,
    if (replay_index == 0) all { start_direct_turn("a1", "s1"), replay_action' = observed("direct", "a1", "s1", 0, 0) }
    else if (replay_index == 1) all { enqueue("a1", "s1"), replay_action' = observed("enqueue", "a1", "s1", 0, 0) }
    else if (replay_index == 2) all { enqueue("a1", "s2"), replay_action' = observed("enqueue", "a1", "s2", 0, 0) }
    else if (replay_index == 3) all { enqueue("a1", "s2"), replay_action' = observed("enqueue", "a1", "s2", 0, 0) }
    else if (replay_index == 4) all { enqueue("a1", "s3"), replay_action' = observed("enqueue", "a1", "s3", 0, 0) }
    else if (replay_index == 5) all { cancel_item("a2", 1), replay_action' = observed("cancel", "a2", "", 1, 0) }
    else if (replay_index == 6) all { cancel_item("a1", 1), replay_action' = observed("cancel", "a1", "", 1, 0) }
    else if (replay_index == 7) all { turn_complete(1), replay_action' = observed("complete", "", "", 0, 1) }
    else if (replay_index == 8) all { enqueue("a1", "s4"), replay_action' = observed("enqueue", "a1", "s4", 0, 0) }
    else if (replay_index == 9) all { crash_or_kill(2), replay_action' = observed("child_crash", "", "", 0, 2) }
    else if (replay_index == 10) all { start_direct_turn("a2", "s1"), replay_action' = observed("direct", "a2", "s1", 0, 0) }
    else if (replay_index == 11) all { enqueue("a2", "s2"), replay_action' = observed("enqueue", "a2", "s2", 0, 0) }
    else if (replay_index == 12) all { daemon_crash, replay_action' = observed("daemon_crash", "", "", 0, 0) }
    else if (replay_index == 13) all { restart_daemon, replay_action' = observed("restart", "", "", 0, 0) }
    else if (replay_index == 14) all { resume_queue("a2"), replay_action' = observed("resume", "a2", "", 0, 0) }
    else if (replay_index == 15) all { turn_complete(4), replay_action' = observed("complete", "", "", 0, 4) }
    else if (replay_index == 16) all { resume_queue("a1"), replay_action' = observed("resume", "a1", "", 0, 0) }
    else if (replay_index == 17) all { turn_complete(5), replay_action' = observed("complete", "", "", 0, 5) }
    else if (replay_index == 18) all { enqueue_with_pre_exec_refusal("a2", "s3", false), replay_action' = observed("pre_exec_refusal", "a2", "s3", 0, 0) }
    else if (replay_index == 19) all { cancel_item("a2", 5), replay_action' = observed("cancel", "a2", "", 5, 0) }
    else all { false, s' = s, replay_action' = replay_action },
  }

  val replay_done = replay_index == 20
}
