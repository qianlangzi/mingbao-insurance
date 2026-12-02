from app.domain.rules import require


class WorkflowService:
    """Dispatch validated commands; domain services own their individual transitions."""

    def __init__(self, repo, plans, quotes, payments, handoffs):
        self.repo, self.handoffs = repo, handoffs
        self.handlers = {
            **{
                name: plans.choose
                for name in (
                    "recommend",
                    "accept_recommendation",
                    "use_last_year",
                    "reopen_plan",
                )
            },
            "confirm_plan": plans.confirm_plan,
            "confirm_info": quotes.confirm_info,
            "quote": quotes.quote,
            "resubmit": quotes.resubmit,
            "create_payment": payments.create_payment,
            "cancel_payment": payments.cancel_payment,
            "verify_payment": payments.verify_payment,
        }

    def action(self, case_id, actor, command):
        with self.repo.edit(case_id, actor, command.action) as case:
            if command.action == "handoff":
                self.handoffs.open(case, command.reason or "用户请求人工协助")
            elif command.action == "resume":
                require(actor["role"] == "salesperson", "业务员处理工单后才能恢复", 403)
                require(
                    case["stage"] == "human" and case["handoff"]["status"] == "resolved",
                    "请先填写人工处理结论",
                )
                case["stage"] = case["handoff"]["resume_stage"]
                self.repo.message(
                    case, "assistant", "人工处理完成，已恢复办理。请重新核对变更信息。"
                )
            else:
                self.apply_action(case, command)
            self.repo.event(case, command.action, "操作已完成")
        return case

    def apply_action(self, case, command):
        require(case["stage"] != "human", "人工正在接管此会话，请等待处理")
        require(command.action in self.handlers, "不支持此操作", 422)
        self.handlers[command.action](case, command)
