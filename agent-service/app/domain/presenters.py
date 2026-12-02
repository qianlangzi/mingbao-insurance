import copy


def public_case(case):
    result = copy.deepcopy(case)
    for document in result["documents"].values():
        document.pop("path", None)
        document.pop("object_key", None)
    if result.get("payment"):
        result["payment"].pop("provider_paid", None)
    return result
