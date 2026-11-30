class Reflection:
    def check_result(self, result):
        return check_result(result)

    def analyze_failure(self, result):
        if not isinstance(result, dict):
            return {"action": "stop"}

        error = str(result.get("error", "")).lower()

        if "no element" in error:
            return {"action": "reanalyze_dom"}

        if "timeout" in error:
            return {"action": "retry"}

        return {"action": "stop"}


def _check_one(result):
    if result is None:
        return False, "empty result"

    if isinstance(result, dict):
        if result.get("blocked") is True:
            return False, result.get("error", "操作遭到限制")

        if result.get("success") is False:
            return False, result.get("error", "unknown error")

        return True, None

    if isinstance(result, (list, tuple)):
        return check_result(result)["success"], None

    return bool(result), None


def check_result(result):
    if result is None:
        return {
            "success": False,
            "error": "empty result",
        }

    if isinstance(result, (list, tuple)):
        if not result:
            return {
                "success": False,
                "error": "empty result list",
                "results": result,
            }

        errors = []

        for index, item in enumerate(result):
            ok, error = _check_one(item)

            if not ok:
                errors.append(
                    f"第 {index + 1} 項：{error or '執行失敗'}"
                )

        return {
            "success": not errors,
            "error": "\n".join(errors) if errors else None,
            "results": result,
        }

    ok, error = _check_one(result)

    return {
        "success": ok,
        "error": error,
    }
