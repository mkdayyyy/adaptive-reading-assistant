"""T22 rules applied inside the T18 event transaction."""

import json
from pathlib import Path
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .store import ROOT, SessionError, encode, now

BASELINE_MODE = "baseline_m1"
LEVELS = ("M1", "M2", "M3")


class AdaptationPolicy(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)
    version: str = Field(min_length=1)
    quiz_increase_below: float = Field(ge=0, le=100)
    quiz_decrease_at_least: float = Field(ge=0, le=100)

    @model_validator(mode="after")
    def ordered_thresholds(self):
        if self.quiz_increase_below >= self.quiz_decrease_at_least:
            raise ValueError("Quiz thresholds must be ordered")
        return self


def load_policy(path=None):
    return AdaptationPolicy.model_validate_json(
        Path(path or ROOT / "config/adaptation.json").read_text(encoding="utf-8")
    )


def invalidate(db, session_id, *, boundary=False):
    db.execute("UPDATE reading_level_proposals SET status='stale' WHERE session_id=? AND status='pending'", (session_id,))
    db.execute("UPDATE reading_adaptation SET context_version=context_version+1 WHERE session_id=?", (session_id,))
    if boundary:
        cutoff = db.execute("SELECT COALESCE(MAX(sequence),0) FROM reading_events").fetchone()[0]
        db.execute("UPDATE reading_adaptation SET evidence_cutoff=? WHERE session_id=?", (cutoff, session_id))


def evidence_signals(db, state, payload, policy):
    signals, descriptions = [], []
    settings = db.execute("SELECT * FROM reading_adaptation WHERE session_id=?", (state["session_id"],)).fetchone()
    require_current = state["experimental_mode"] != BASELINE_MODE and not settings["keep_level"]
    if payload["feedback_id"] is not None:
        row = db.execute("""SELECT f.*,q.answer_level,q.request_json,e.sequence
            FROM reading_feedback f JOIN reading_queries q USING(query_id)
            JOIN reading_events e ON e.event_id=f.event_id
            WHERE f.feedback_id=? AND f.session_id=?""", (payload["feedback_id"], state["session_id"])).fetchone()
        if row is None:
            raise SessionError(404, "FEEDBACK_NOT_FOUND", "Feedback không thuộc phiên này.")
        latest = db.execute("SELECT query_id FROM reading_queries WHERE session_id=? AND status!='failed' ORDER BY rowid DESC LIMIT 1", (state["session_id"],)).fetchone()
        latest_feedback = db.execute("SELECT feedback_id FROM reading_feedback WHERE session_id=? ORDER BY rowid DESC LIMIT 1", (state["session_id"],)).fetchone()
        request = json.loads(row["request_json"])
        if require_current and (row["sequence"] <= settings["evidence_cutoff"] or row["answer_level"] != state["current_level"]
                or latest["query_id"] != row["query_id"]
                or latest_feedback["feedback_id"] != payload["feedback_id"]
                or request.get("document_id") not in (None, state["document_id"])):
            raise SessionError(409, "STALE_EVIDENCE", "Feedback thuộc ngữ cảnh đọc trước đó.")
        signals.append(-1 if row["understood"] else 1)
        descriptions.append("Bạn báo đã hiểu câu trả lời." if row["understood"] else "Bạn báo chưa hiểu câu trả lời.")
    if payload["quiz_attempt_id"] is not None:
        row = db.execute("""SELECT q.result_json,e.current_level,e.sequence FROM reading_quizzes q
            JOIN reading_events e USING(event_id) WHERE q.attempt_id=? AND q.session_id=?""",
            (payload["quiz_attempt_id"], state["session_id"])).fetchone()
        if row is None:
            raise SessionError(404, "QUIZ_NOT_FOUND", "Lượt quiz không thuộc phiên này.")
        result = json.loads(row["result_json"])
        latest = db.execute("SELECT attempt_id FROM reading_quizzes WHERE session_id=? ORDER BY rowid DESC LIMIT 1", (state["session_id"],)).fetchone()
        if require_current and (row["sequence"] <= settings["evidence_cutoff"] or row["current_level"] != state["current_level"]
                or result["document_id"] != state["document_id"] or latest["attempt_id"] != payload["quiz_attempt_id"]):
            raise SessionError(409, "STALE_EVIDENCE", "Quiz thuộc ngữ cảnh đọc trước đó.")
        score = result["score"]["percentage"]
        direction = 0
        if score < policy.quiz_increase_below:
            direction = 1
        elif score >= policy.quiz_decrease_at_least:
            direction = -1
        signals.append(direction)
        descriptions.append(f"Quiz đạt {score:g}% ({result['score']['correct']}/{result['score']['total']}).")
    return signals, " ".join(descriptions)


def evaluate(db, state, envelope, payload, policy):
    session_id = state["session_id"]
    signals, reason = evidence_signals(db, state, payload, policy)
    settings = db.execute("SELECT * FROM reading_adaptation WHERE session_id=?", (session_id,)).fetchone()
    result = {"outcome": "keep", "reason_code": "neutral", "reason": reason,
              "from_level": state["current_level"], "to_level": state["current_level"],
              "proposal_id": None, "evidence": payload, "policy": policy.model_dump()}
    evidence_key = encode(payload)
    prior = db.execute("SELECT proposal_id FROM reading_level_proposals WHERE session_id=? AND evidence_key=?", (session_id, evidence_key)).fetchone()
    if state["experimental_mode"] == BASELINE_MODE:
        result.update(outcome="suppressed", reason_code="baseline", reason="Baseline luôn dùng M1.")
    elif settings["keep_level"]:
        result.update(outcome="suppressed", reason_code="level_held", reason=f"Bạn đang giữ mức {state['current_level']}.")
    elif prior is not None:
        result.update(outcome="suppressed", reason_code="evidence_used", reason="Đã xử lý đề nghị từ dữ liệu này.", proposal_id=prior["proposal_id"])
    else:
        active = set(signals) - {0}
        if len(active) > 1:
            result.update(reason_code="conflicting_signals", reason=reason + " Quiz và feedback cho tín hiệu khác nhau. Hệ thống giữ mức hiện tại.")
        elif active:
            direction = next(iter(active))
            index = LEVELS.index(state["current_level"])
            target = LEVELS[max(0, min(2, index + direction))]
            if target == state["current_level"]:
                result.update(reason_code="level_boundary", reason=reason + " Đã chạm giới hạn mức hỗ trợ.")
            else:
                invalidate(db, session_id)
                context = db.execute("SELECT context_version FROM reading_adaptation WHERE session_id=?", (session_id,)).fetchone()[0]
                proposal_id = str(uuid4())
                result.update(outcome="proposed", reason_code="increase" if direction == 1 else "decrease",
                              to_level=target, proposal_id=proposal_id,
                              reason=reason + f" Đề nghị {target} cho câu hỏi tiếp theo. Bạn quyết định có đổi mức hay không.")
                db.execute("""INSERT INTO reading_level_proposals
                    (proposal_id,session_id,event_id,from_level,to_level,status,context_version,evidence_key,reason,policy_json,created_at)
                    VALUES (?,?,?,?,?,'pending',?,?,?,?,?)""",
                    (proposal_id, session_id, envelope["event_id"], state["current_level"], target,
                     context, evidence_key, result["reason"], encode(policy.model_dump()), now()))
    db.execute("INSERT INTO reading_adaptation_evaluations VALUES (?,?,?)", (envelope["event_id"], session_id, encode(result)))


def decide(db, state, payload, policy):
    row = db.execute("SELECT * FROM reading_level_proposals WHERE proposal_id=? AND session_id=?", (payload["proposal_id"], state["session_id"])).fetchone()
    if row is None:
        raise SessionError(404, "PROPOSAL_NOT_FOUND", "Đề nghị không thuộc phiên này.")
    settings = db.execute("SELECT * FROM reading_adaptation WHERE session_id=?", (state["session_id"],)).fetchone()
    if (row["status"] != "pending" or settings["context_version"] != row["context_version"]
            or settings["keep_level"] or state["experimental_mode"] == BASELINE_MODE
            or state["current_level"] != row["from_level"] or json.loads(row["policy_json"]) != policy.model_dump()):
        raise SessionError(409, "STALE_PROPOSAL", "Đề nghị đã được xử lý hoặc ngữ cảnh đã thay đổi.")
    status = "accepted" if payload["decision"] == "accept" else "rejected"
    db.execute("UPDATE reading_level_proposals SET status=?,decided_at=? WHERE proposal_id=?", (status, now(), row["proposal_id"]))
    if status == "accepted":
        state["current_level"] = row["to_level"]
        invalidate(db, state["session_id"], boundary=True)


def apply_adaptation(db, state, previous, event_type, payload, envelope, policy):
    session_id = state["session_id"]
    db.execute("INSERT INTO reading_adaptation(session_id) VALUES (?) ON CONFLICT DO NOTHING", (session_id,))
    before_lock = db.execute("SELECT keep_level FROM reading_adaptation WHERE session_id=?", (session_id,)).fetchone()[0]
    if event_type == "level.changed" and state["experimental_mode"] == BASELINE_MODE and payload["level"] != "M1":
        raise SessionError(409, "BASELINE_LEVEL_LOCKED", "Baseline luôn dùng M1.")
    if event_type == "query.completed" and payload["experimental_mode"] == BASELINE_MODE:
        if payload["request"]["level"] != "M1" or payload["response"]["level"] != "M1":
            raise SessionError(422, "BASELINE_LEVEL_MISMATCH", "Lượt hỏi baseline phải dùng và trả mức M1.")
    if event_type == "adaptation.settings_changed":
        if payload["keep_level"] is not None:
            db.execute("UPDATE reading_adaptation SET keep_level=? WHERE session_id=?", (int(payload["keep_level"]), session_id))
        if payload["mode"] is not None:
            state["experimental_mode"] = payload["mode"]
    if state["experimental_mode"] == BASELINE_MODE:
        state["current_level"] = "M1"
    after_lock = db.execute("SELECT keep_level FROM reading_adaptation WHERE session_id=?", (session_id,)).fetchone()[0]
    if any(state[key] != previous[key] for key in ("current_level", "experimental_mode", "document_id")):
        invalidate(db, session_id, boundary=True)
    elif before_lock != after_lock or event_type in ("query.completed", "feedback.submitted", "quiz.completed"):
        invalidate(db, session_id)
    if event_type == "adaptation.evaluated":
        evaluate(db, state, envelope, payload, policy)
    elif event_type == "adaptation.decided":
        decide(db, state, payload, policy)


def adaptation_state(db, state, policy, event_id=None):
    settings = db.execute("SELECT keep_level FROM reading_adaptation WHERE session_id=?", (state["session_id"],)).fetchone()
    pending = db.execute("SELECT * FROM reading_level_proposals WHERE session_id=? AND status='pending'", (state["session_id"],)).fetchone()
    proposal = None
    if pending is not None and json.loads(pending["policy_json"]) == policy.model_dump():
        proposal = dict(pending)
        proposal["evidence"] = json.loads(proposal.pop("evidence_key"))
        proposal["policy"] = json.loads(proposal.pop("policy_json"))
    evaluation = None
    if event_id:
        row = db.execute("SELECT result_json FROM reading_adaptation_evaluations WHERE event_id=? AND session_id=?", (event_id, state["session_id"])).fetchone()
        if row:
            evaluation = json.loads(row["result_json"])
    return {
        "session_id": state["session_id"], "revision": state["revision"],
        "current_level": state["current_level"], "effective_level": "M1" if state["experimental_mode"] == BASELINE_MODE else state["current_level"],
        "experimental_mode": state["experimental_mode"], "keep_level": bool(settings and settings["keep_level"]),
        "pending_proposal": proposal, "evaluation": evaluation, "policy": policy.model_dump(),
    }
