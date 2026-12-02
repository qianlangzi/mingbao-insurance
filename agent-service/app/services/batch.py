from app.core.exceptions import ApplicationError
from app.domain.presenters import public_case
from app.domain.rules import require, validate
from app.models import CreateInput, IdentityInput, VehicleInput


class BatchService:
    def __init__(self, cases, intake, plans, workflow):
        self.cases, self.intake, self.plans, self.workflow = (
            cases,
            intake,
            plans,
            workflow,
        )

    @staticmethod
    def authorize(actor):
        require(actor["role"] == "salesperson", "批量操作仅向业务员开放", 403)

    def create(self, data, actor):
        self.authorize(actor)
        results = []
        for identifier in dict.fromkeys(data.identifiers):
            try:
                parsed = CreateInput(identifier=identifier)
                results.append(
                    {
                        "identifier": identifier,
                        "ok": True,
                        "case": public_case(self.cases.create(actor, parsed.identifier)),
                    }
                )
            except (ApplicationError, ValueError) as exc:
                results.append({"identifier": identifier, "ok": False, "error": str(exc)})
        return {"results": results}

    def actions(self, data, actor):
        self.authorize(actor)
        require(
            data.command.action
            in (
                "use_last_year",
                "confirm_plan",
                "confirm_info",
                "quote",
                "resubmit",
                "create_payment",
                "verify_payment",
                "handoff",
            ),
            "该动作需要逐车办理",
            422,
        )
        return self.each(
            data.case_ids,
            lambda case_id: self.workflow.action(case_id, actor, data.command),
        )

    def prepare(self, data, actor):
        self.authorize(actor)
        require(
            data.operation == "lookup_renewal" or data.reviewed,
            "请先逐车审阅要确认的资料",
            422,
        )
        if data.operation == "save_plan":
            require(data.plan is not None, "请填写完整方案", 422)

        def execute(case_id):
            case = self.cases.get(case_id, actor)
            if data.operation == "lookup_renewal":
                return self.intake.renewal(
                    case_id,
                    actor,
                    case["vehicle"].get("plate") or case["vehicle"].get("vin", ""),
                )
            if data.operation == "confirm_vehicle":
                return self.intake.vehicle(case_id, actor, validate(VehicleInput, case["vehicle"]))
            if data.operation == "confirm_identity":
                return self.intake.identity(
                    case_id, actor, validate(IdentityInput, case["identity"])
                )
            return self.plans.plan(case_id, actor, data.plan.model_dump(mode="json"))

        return self.each(data.case_ids, execute)

    @staticmethod
    def each(case_ids, execute):
        results = []
        for case_id in dict.fromkeys(case_ids):
            try:
                results.append(
                    {
                        "case_id": case_id,
                        "ok": True,
                        "case": public_case(execute(case_id)),
                    }
                )
            except ApplicationError as exc:
                results.append({"case_id": case_id, "ok": False, "error": exc.message})
        return {"results": results}
