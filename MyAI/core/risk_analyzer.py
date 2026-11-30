import re


def analyze(action):
    if not isinstance(action, dict):
        return {
            "level": "HIGH",
            "reason": "未知操作格式",
        }

    tool = action.get("tool")
    command = str(action.get("command", ""))

    # 舊版 Browser command 格式相容。
    if tool == "browser" and command:
        lower_command = command.lower()

        if lower_command.startswith("open"):
            action["action"] = "open"
            action["url"] = command[4:].strip()
        elif lower_command.startswith("打開"):
            action["action"] = "open"
            action["url"] = command[2:].strip()
        elif lower_command.startswith("開啟"):
            action["action"] = "open"
            action["url"] = command[2:].strip()

    # 明確低風險工具。Browser 不可在這裡提前放行。
    if tool in {
        "system_info",
        "current_time",
        "file_manager",
        "project_scanner",
        "knowledge_search",
    }:
        return {
            "level": "LOW",
            "reason": "安全查詢操作",
        }

    # Browser 必須依實際操作判斷。
    if tool == "browser":
        action_name = str(action.get("action", "")).lower()

        if action_name in {
            "open",
            "wait",
            "find_element",
            "analyze_dom",
            "read",
            "search",
        }:
            return {
                "level": "LOW",
                "reason": "瀏覽查詢操作",
            }

        if action_name in {
            "click",
            "click_element",
            "type",
            "submit",
        }:
            return {
                "level": "MEDIUM",
                "reason": "瀏覽器互動操作需要確認",
            }

        return {
            "level": "MEDIUM",
            "reason": "未知或未分類的瀏覽器操作需要確認",
        }

    if tool == "shell":
        normalized = command.strip().lower()

        dangerous_patterns = [
            r"(^|[;&|]\s*)rm(\s|$)",
            r"\bdelete\b",
            r"\bchmod\b",
            r"\bchown\b",
            r"\bmkfs\b",
            r"\bfdisk\b",
            r"\bdd\s+",
            r"\bsudo\b",
            r"\bsu\s",
            r"\bshutdown\b",
            r"\breboot\b",
            r"\bapt\s+install\b",
            r"\bpkg\s+install\b",
            r"\bcurl\b.*\|\s*(sh|bash)",
            r"\bwget\b.*\|\s*(sh|bash)",
        ]

        for pattern in dangerous_patterns:
            if re.search(pattern, normalized):
                return {
                    "level": "HIGH",
                    "reason": f"危險 Shell 指令：{pattern}",
                }

        return {
            "level": "MEDIUM",
            "reason": "Shell 操作需要使用者確認",
        }

    if tool == "memory":
        return {
            "level": "MEDIUM",
            "reason": "修改長期記憶需要確認",
        }

    return {
        "level": "MEDIUM",
        "reason": "未知工具需要確認",
    }
