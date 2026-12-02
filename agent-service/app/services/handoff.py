from app.domain.rules import require
from app.models import now


class HandoffService:
    def __init__(self, repo, provider):
        self.repo, self.provider = repo, provider

    def open(self, case, reason):
        if case["handoff"] and case["handoff"]["status"] == "open":
            return
        ticket = self.provider.handoff(case, reason)
        require(isinstance(ticket.get("id"), str), "人工服务返回结果不完整", 502)
        ticket.update({"status": "open", "resume_stage": case["stage"], "reason": reason})
        case["handoff"] = ticket
        case["stage"] = "human"
        self.repo.message(
            case,
            "assistant",
            f"已创建人工工单 {ticket['id']}，原因：{reason}。业务员处理后可恢复办理。",
        )
        self.repo.event(case, "handoff", reason)

    def resolve(self, case_id, actor, note):
        require(actor["role"] == "salesperson", "仅归属业务员可处理工单", 403)
        with self.repo.edit(case_id, actor, "handoff_resolved") as case:
            require(
                case["stage"] == "human" and case["handoff"]["status"] == "open",
                "没有待处理的人工工单",
            )
            case["handoff"].update({"status": "resolved", "resolution": note, "resolved_at": now()})
            for name in ("vehicle", "identity"):
                proposal = case.pop("proposed_" + name, None)
                if proposal:
                    case["handoff"]["approved_" + name] = proposal
                    case[name] = proposal
            self.repo.message(case, "assistant", f"人工处理意见：{note}")
            self.repo.event(case, "human_resolved", note)
        return case
