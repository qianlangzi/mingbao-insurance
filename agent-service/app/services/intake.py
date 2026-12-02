from app.domain.rules import editable, invalidate, require, validate
from app.models import VehicleInput


class IntakeService:
    def __init__(self, repo, provider, handoffs):
        self.repo, self.provider, self.handoffs = repo, provider, handoffs

    def renewal(self, case_id, actor, identifier):
        with self.repo.edit(case_id, actor, "renewal_lookup") as case:
            editable(case)
            require(case["stage"] == "collect", "请在信息收集阶段查询续保记录")
            history = self.provider.renewal(identifier, actor)
            require(
                history.get("documents_verified") is True,
                "历史车辆材料未核验，请上传行驶证",
                422,
            )
            vehicle = validate(VehicleInput, history.get("vehicle", {}))
            require(
                identifier in (vehicle["plate"], vehicle["vin"]),
                "续保服务返回的车辆与查询条件不一致",
                502,
            )
            require(
                not case["vehicle"].get("plate") or case["vehicle"]["plate"] == vehicle["plate"],
                "查询车辆与当前会话不一致，请新建该车会话",
            )
            require(
                not case["vehicle"].get("vin") or case["vehicle"]["vin"] == vehicle["vin"],
                "查询车架号与当前会话不一致",
            )
            case["renewal"] = history
            case["vehicle"] = vehicle
            case["title"] = vehicle["plate"] or vehicle["vin"]
            case["vehicle_confirmed"] = False
            invalidate(case)
            self.repo.message(
                case,
                "assistant",
                f"已找到 {case['title']} 的上年信息，请核对车辆资料。可沿用去年方案，并确认本次起保日。",
            )
        return case

    def vehicle(self, case_id, actor, data):
        with self.repo.edit(case_id, actor, "vehicle_review") as case:
            editable(case)
            require(case["stage"] != "human", "人工工单处理后可继续确认资料")
            require(
                case["renewal"]
                or all(k in case["documents"] for k in ("license_front", "license_back")),
                "请先上传行驶证正副页",
            )
            previous = case["vehicle"]
            # OCR 关键字段冲突触发人工；业务员可在工单处理后提交修正信息。
            conflicts = [
                k
                for k in ("plate", "vin", "owner_name", "use_type")
                if previous.get(k) and previous[k] != data[k]
            ]
            if conflicts and not (
                case["handoff"] and case["handoff"].get("approved_vehicle") == data
            ):
                case["proposed_vehicle"] = data
                self.handoffs.open(case, "行驶证识别信息与确认信息不一致，请人工核对")
                case["handoff"]["resume_stage"] = "collect"
                case["vehicle_confirmed"] = False
                case["plan_confirmed"] = False
                invalidate(case)
            else:
                case["vehicle"] = data
                case["title"] = data["plate"] or data["vin"]
                case["vehicle_confirmed"] = True
                case["plan_confirmed"] = False
                invalidate(case)
                case["stage"] = "recommend"
                if data["use_type"] == "营运" or data["vehicle_type"] != "客车" or data["modified"]:
                    self.handoffs.open(case, "营运、特种或改装车辆需核实专项材料及承保方案")
                elif data["is_transfer"] and "transfer_proof" not in case["documents"]:
                    self.repo.message(
                        case,
                        "assistant",
                        "车辆信息已确认。过户车辆请补充过户凭证，再确认方案。",
                    )
                else:
                    self.repo.message(
                        case,
                        "assistant",
                        "车辆信息已确认。告诉我期望的保司和险种，例如“平安交三，三者200万”，也可以在方案面板选择。",
                    )
            self.repo.event(case, "vehicle_confirmed", case["title"])
        return case

    def identity(self, case_id, actor, data):
        with self.repo.edit(case_id, actor, "identity_review") as case:
            editable(case)
            require(case["stage"] != "human", "请先完成人工处理")
            require(case["plan_confirmed"], "请先确认投保方案")
            require(
                all(k in case["documents"] for k in ("id_front", "id_back")),
                "请上传身份证正反面",
            )
            if (
                data["applicant_name"] != case["vehicle"]["owner_name"]
                or data["applicant_id"] != data["owner_id"]
            ):
                require(
                    bool(data["relation"]) and data["relation"] != "本人",
                    "投保人与车主不同时，请说明双方关系",
                    422,
                )
            if (
                data["insured_name"] != data["applicant_name"]
                or data["insured_id"] != data["applicant_id"]
            ):
                require(
                    bool(data["insured_relation"]) and data["insured_relation"] != "本人",
                    "被保险人与投保人不同时，请说明双方关系",
                    422,
                )
            fields = case["documents"]["id_front"]["ocr"]["fields"]
            conflicts = [
                k
                for k in ("applicant_name", "applicant_id")
                if fields.get(k) and fields[k] != data[k]
            ]
            if conflicts and not (
                case["handoff"] and case["handoff"].get("approved_identity") == data
            ):
                case["proposed_identity"] = data
                self.handoffs.open(case, "身份证识别信息存在差异，需要人工核对")
                case["handoff"]["resume_stage"] = "identity"
                case["identity_confirmed"] = False
                invalidate(case)
            else:
                case["identity"] = data
                case["identity_confirmed"] = True
                invalidate(case)
                case["stage"] = "review"
                self.repo.message(
                    case,
                    "assistant",
                    "身份材料已齐全。请核对车辆、投保人、被保险人、方案及起保日，确认后可报价并提交核保。",
                )
            self.repo.event(case, "identity_updated", "身份材料已核对")
        return case
