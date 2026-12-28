// Tier-2 concurrent protocol model for AgentsQuarters team-step reporting & supersession (S-12).
// Models the concurrent layer above `aq_pilot/core/src/report_gate.kova::StepAttemptState.may_report`:
// two executions (`exec1`, `exec2`), lifecycle (`Queued -> Running -> Reported | Superseded`),
// wake queue, and concurrent retry/supersede/report/cancel interleavings.
module aq_report_gate {
  type Attempt = {
    step_id: str, attempt_no: int, state: str, assigned_exec: str,
    reported_by: str, reported_exec_active: bool,
    reported_while_queued: bool, reported_from_sup: bool,
  }
  type State = {
    active_exec: str -> str, attempts: int -> Attempt, next_id: int,
    wake_queue: Set[int], superseded_ids: Set[int], rejected_reports: int,
  }

  pure val STEPS: Set[str] = Set("s1", "s2")
  pure val EXECS: Set[str] = Set("exec1", "exec2")
  pure val STATES: Set[str] = Set("Queued", "Running", "Reported", "Superseded")
  pure val MAX_ATTEMPTS: int = 6
  var s: State

  // Mirrors `aq_pilot/core/src/report_gate.kova::StepAttemptState.may_report` (S-12).
  pure def may_report(
    state: str, superseded: bool, queued: bool, assigned: str, active: str, caller: str,
  ): bool = and {
    state == "Running", not(superseded), not(queued),
    assigned != "", active != "", assigned == caller, caller == active,
  }

  pure def attempts_of(x: State, st: str): Set[int] =
    x.attempts.keys().filter(id => x.attempts.get(id).step_id == st)
  pure def has_reported(x: State, st: str): bool =
    attempts_of(x, st).exists(id => x.attempts.get(id).state == "Reported")
  pure def max_attempt_no(x: State, st: str): int =
    attempts_of(x, st).fold(0, (b, id) =>
      if (x.attempts.get(id).attempt_no > b) x.attempts.get(id).attempt_no else b
    )
  pure def is_superseded(x: State, id: int): bool = {
    val att = x.attempts.get(id)
    x.superseded_ids.contains(id) or
      attempts_of(x, att.step_id).exists(o => x.attempts.get(o).attempt_no > att.attempt_no)
  }

  pure def supersede_open(x: State, st: str): State = {
    val open = attempts_of(x, st).filter(id => Set("Queued", "Running").contains(x.attempts.get(id).state))
    { ...x,
      attempts: open.fold(x.attempts, (m, id) => m.set(id, { ...m.get(id), state: "Superseded" })),
      wake_queue: x.wake_queue.exclude(open),
      superseded_ids: x.superseded_ids.union(open) }
  }

  action init = s' = {
    active_exec: Map("s1" -> "", "s2" -> ""), attempts: Map(), next_id: 1,
    wake_queue: Set(), superseded_ids: Set(), rejected_reports: 0,
  }

  action start_exec(st: str, ex: str): bool = all {
    STEPS.contains(st), EXECS.contains(ex), s.active_exec.get(st) != ex,
    s' = { ...s, active_exec: s.active_exec.set(st, ex) },
  }
  action cancel_exec(st: str): bool = all {
    STEPS.contains(st), s.active_exec.get(st) != "",
    s' = { ...s, active_exec: s.active_exec.set(st, "") },
  }

  action spawn_or_retry(st: str): bool = {
    val cleared = supersede_open(s, st)
    val id = cleared.next_id
    val att: Attempt = {
      step_id: st, attempt_no: max_attempt_no(cleared, st) + 1, state: "Queued",
      assigned_exec: "", reported_by: "",
      reported_exec_active: false, reported_while_queued: false, reported_from_sup: false,
    }
    all {
      STEPS.contains(st), s.next_id <= MAX_ATTEMPTS, not(has_reported(s, st)),
      s' = { ...cleared, attempts: cleared.attempts.put(id, att),
        next_id: id + 1, wake_queue: cleared.wake_queue.union(Set(id)) },
    }
  }

  action deliver_wake(id: int, ex: str): bool = all {
    s.wake_queue.contains(id), s.attempts.keys().contains(id),
    {
      val att = s.attempts.get(id)
      all {
        ex != "", s.active_exec.get(att.step_id) == ex, not(is_superseded(s, id)),
        att.state == "Queued" or (att.state == "Running" and att.assigned_exec == ex),
        s' = { ...s, wake_queue: s.wake_queue.exclude(Set(id)),
          attempts: s.attempts.set(id, { ...att, state: "Running", assigned_exec: ex }) },
      }
    }
  }

  action enqueue_wake(id: int): bool = all {
    s.attempts.keys().contains(id), not(s.wake_queue.contains(id)),
    s.attempts.get(id).state == "Running", not(is_superseded(s, id)),
    s' = { ...s, wake_queue: s.wake_queue.union(Set(id)) },
  }

  action cancel_attempt(id: int): bool = all {
    s.attempts.keys().contains(id), Set("Queued", "Running").contains(s.attempts.get(id).state),
    s' = { ...s, attempts: s.attempts.set(id, { ...s.attempts.get(id), state: "Superseded" }),
      wake_queue: s.wake_queue.exclude(Set(id)), superseded_ids: s.superseded_ids.union(Set(id)) },
  }

  action report(id: int, caller: str): bool = all {
    s.attempts.keys().contains(id), EXECS.contains(caller),
    {
      val att = s.attempts.get(id)
      val sup = is_superseded(s, id)
      val queued = s.wake_queue.contains(id)
      val active = s.active_exec.get(att.step_id)
      if (may_report(att.state, sup, queued, att.assigned_exec, active, caller)) {
        s' = { ...s, attempts: s.attempts.set(id, { ...att, state: "Reported", reported_by: caller,
          reported_exec_active: (caller == active and caller == att.assigned_exec),
          reported_while_queued: queued, reported_from_sup: (att.state == "Superseded" or sup) }) }
      } else {
        s' = { ...s, rejected_reports: s.rejected_reports + 1 }
      }
    }
  }

  action step = any {
    { nondet st = STEPS.oneOf(); nondet ex = EXECS.oneOf(); start_exec(st, ex) },
    { nondet st = STEPS.oneOf(); cancel_exec(st) },
    { nondet st = STEPS.oneOf(); spawn_or_retry(st) },
    { nondet id = s.wake_queue.oneOf(); nondet ex = EXECS.oneOf(); deliver_wake(id, ex) },
    { nondet id = s.attempts.keys().oneOf(); enqueue_wake(id) },
    { nondet id = s.attempts.keys().oneOf(); cancel_attempt(id) },
    { nondet id = s.attempts.keys().oneOf(); nondet ex = EXECS.oneOf(); report(id, ex) },
  }

  val inv_no_double_report = STEPS.forall(st =>
    attempts_of(s, st).filter(id => s.attempts.get(id).state == "Reported").size() <= 1
  )
  val inv_superseded_cannot_report = and {
    s.superseded_ids.forall(id => s.attempts.keys().contains(id) and s.attempts.get(id).state == "Superseded"),
    s.attempts.keys().forall(id =>
      not(s.attempts.get(id).reported_from_sup)
      and (s.attempts.get(id).state != "Reported" or not(is_superseded(s, id)))
    ),
  }
  val inv_wrong_exec_cannot_report = s.attempts.keys().forall(id => {
    val a = s.attempts.get(id)
    a.state != "Reported" or (EXECS.contains(a.reported_by) and a.reported_by == a.assigned_exec and a.reported_exec_active)
  })
  val inv_queued_cannot_report = and {
    s.wake_queue.forall(id => s.attempts.keys().contains(id) and s.attempts.get(id).state != "Reported"),
    s.attempts.keys().forall(id => not(s.attempts.get(id).reported_while_queued)),
  }
  val all_invariants = and {
    inv_no_double_report, inv_superseded_cannot_report, inv_wrong_exec_cannot_report,
    inv_queued_cannot_report, s.attempts.keys().forall(id => STATES.contains(s.attempts.get(id).state)),
  }

  run test_supersede_blocks_stale_exec1 =
    init.then(start_exec("s1", "exec1")).then(spawn_or_retry("s1")).then(deliver_wake(1, "exec1"))
      .then(spawn_or_retry("s1")).then(start_exec("s1", "exec2")).then(report(1, "exec1"))
      .then(deliver_wake(2, "exec2")).then(report(2, "exec2"))
      .expect(s.attempts.get(1).state == "Superseded" and s.attempts.get(2).state == "Reported"
              and s.rejected_reports == 1 and all_invariants)

  run test_queued_wake_blocks_report =
    init.then(start_exec("s1", "exec1")).then(spawn_or_retry("s1")).then(deliver_wake(1, "exec1"))
      .then(enqueue_wake(1)).then(report(1, "exec1")).then(deliver_wake(1, "exec1")).then(report(1, "exec1"))
      .expect(s.attempts.get(1).state == "Reported" and s.rejected_reports == 1 and all_invariants)

  run test_stale_or_cancelled_exec_blocked =
    init.then(start_exec("s1", "exec1")).then(spawn_or_retry("s1")).then(deliver_wake(1, "exec1"))
      .then(cancel_exec("s1")).then(report(1, "exec1")).then(start_exec("s1", "exec2")).then(report(1, "exec2"))
      .expect(s.attempts.get(1).state == "Running" and s.rejected_reports == 2 and all_invariants)
}
