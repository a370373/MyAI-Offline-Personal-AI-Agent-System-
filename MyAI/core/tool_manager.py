import importlib
import inspect

from core.tool_registry import get_tool
from core.tool_result import success, failure


def _invoke_run(module, params):
    run = module.run
    params = dict(params)

    signature = inspect.signature(run)
    accepted = signature.parameters

    # action 是工具路由資訊；若工具函式不接收它，就不傳入。
    if "action" in params and "action" not in accepted:
        params.pop("action")

    # web_search 常用 query；舊提示詞可能產生 keyword。
    if (
        "keyword" in params
        and "query" in accepted
        and "keyword" not in accepted
    ):
        params["query"] = params.pop("keyword")

    try:
        signature.bind(**params)
    except TypeError as keyword_error:
        # 相容 run(args_dict) 這類舊工具介面。
        positional = [
            p for p in accepted.values()
            if p.kind in (
                inspect.Parameter.POSITIONAL_ONLY,
                inspect.Parameter.POSITIONAL_OR_KEYWORD,
            )
        ]

        if len(positional) == 1:
            try:
                signature.bind(params)
            except TypeError:
                raise keyword_error

            return run(params)

        raise keyword_error

    return run(**params)


def run_tool(action):
    if isinstance(action, str):
        name = action
        params = {}

    elif isinstance(action, dict):
        name = action.get("tool")
        params = {
            key: value
            for key, value in action.items()
            if key != "tool"
        }

    else:
        return failure("unknown", "parse", "工具格式錯誤")

    if not name:
        return failure("unknown", "parse", "缺少工具名稱")

    tool_info = get_tool(name)

    if not tool_info:
        return failure(name, "load", "工具不存在")

    module_path = tool_info.get("module")

    if not module_path:
        return failure(name, "load", "工具缺少 module 設定")

    try:
        module = importlib.import_module(module_path)

        if name == "shell":
            command = params.get("command")

            if not command:
                return failure(name, "execute", "缺少 shell 指令")

            result = module.run(command)
            return success(name, "shell", result)

        if name == "file_manager":
            action_type = params.get("action", "list")
            path = params.get("path", "~")

            if action_type == "tree":
                return module.tree(path)

            if action_type == "list":
                return module.list_dir(path)

            if action_type == "read":
                return module.read(path)

            if action_type == "search":
                return module.search(
                    path,
                    params.get("keyword", ""),
                )

            return failure(
                name,
                action_type,
                "未知 file_manager 操作",
            )

        result = _invoke_run(module, params)

        # 保留工具原本的 success/failure 結構。
        if (
            isinstance(result, dict)
            and "success" in result
        ):
            return result

        return success(name, "run", result)

    except Exception as exc:
        return failure(name, "execute", str(exc))
