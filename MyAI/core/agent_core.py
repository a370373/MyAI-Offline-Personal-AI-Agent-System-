import json
import re

from core.result_formatter import format_result
from MoE import route_request
from core.tool_parser import parse_tool
from core.action_controller import execute_actions
from core.planner import create_plan
from core.reflection import Reflection
from core.capability_checker import format_capabilities
from core.permission import check_permission
from core.memory_bridge import process_memory
from core.memory_retriever import search_memory
from core.reflection import check_result
from core.dom_observer import DOMObserver
from core.self_corrector import SelfCorrector
from core.observation import Observation
from core.result_interpreter import ResultInterpreter
from core.task_adapter import adapt
from core.browser_result_formatter import format_browser_result
from core.context_router import get_relevant_context
from core.short_context import (
    save_context,
    load_context,
    clear_context
)

from context_manager import (
    get_pending_action,
    set_pending_action,
    clear_pending_action,
    build_prompt_context,
    get_messages,
    add_message
)

from core.knowledge_manager import get_knowledge
from core.task_router import route_task
from core.browser.intent import resolve_browser_intent
from core.action_planner import ActionPlanner
from core.task_extractor import TaskExtractor
from core.short_context_router import (
    get_follow_up_context
)

MAX_LOOPS = 3

runtime_manager = None



interpreter = ResultInterpreter()


observer = Observation(
    runtime_manager.browser
    if runtime_manager
    else None
)



task_extractor = TaskExtractor()
self_corrector = SelfCorrector(
    runtime_manager.browser
    if runtime_manager
    else None
)



CONFIRM_WORDS = [
    "可以",
    "好",
    "允許",
    "確認",
    "執行",
    "開始"
]




def build_context(user_input, conversation_history=None):

    context = ""

    try:
        knowledge = get_knowledge(
            user_input
        )
    except Exception:
        knowledge = ""

    try:
        memories = search_memory(
            user_input
        )
    except Exception:
        memories = ""


    context += f"""
目前可用能力：

{format_capabilities()}

規則：

- 只能使用存在工具
- 高風險操作需要確認
- 不要編造不存在功能

使用者訊息：

{user_input}

"""


    # 最近對話：只注入當前訊息之前的歷史
    if conversation_history:
        context += "\n最近對話紀錄：\n\n"

        for message in conversation_history[-6:]:
            role = message.get("role", "unknown")
            content = message.get("content", "")
            context += f"{role}:\n{content}\n\n"

    if knowledge:

        context += f"""

相關專案知識：

{knowledge}

"""


    if memories:

        context += f"""

相關記憶：

{memories}

"""


    return context





def _fallback_tool_summary(result, reflection):
    try:
        if isinstance(result, list):
            lines = [
                format_result(item)
                for item in result
                if isinstance(item, dict)
            ]
            if lines:
                return "\n".join(lines)

        if isinstance(result, dict):
            return format_result(result)

        return str(result)
    except Exception:
        return (
            "工具執行結果：\n"
            + json.dumps(
                result,
                ensure_ascii=False,
                default=str,
            )
        )


def _second_round(
    user_input,
    conversation_history,
    action,
    result,
    reflection,
    observation,
    goal_mode=False,
):
    # 第二輪仍走 MoE，不直接呼叫主模型。
    task_context = build_context(
        user_input,
        conversation_history,
    )

    evidence = {
        "requested_task": user_input,
        "executed_action": action,
        "execution_result": result,
        "reflection": reflection,
        "observation": observation,
    }

    evidence_text = json.dumps(
        evidence,
        ensure_ascii=False,
        indent=2,
        default=str,
    )

    # 避免大型 DOM 或工具輸出過度佔用模型上下文。
    if len(evidence_text) > 16000:
        evidence_text = evidence_text[:16000] + "\n[結果已截斷]"

    if goal_mode:
        mode_rules = """
                        ) MyAI Goal Mode 的工具執行後反思階段。

                        ) <goal_decision>...</goal_decision>，不得輸出一般聊天內容或新的 <tool> 呼叫。

JSON 必須包含：
- status：complete、continue 或 stop
- goal_completed：布林值
- user_summary：提供給使用者的結果摘要

complete 時 goal_completed 必須為 true。
continue 或 stop 時 goal_completed 必須為 false。

"""
    else:
        mode_rules = """
                        )

- 根據實際執行結果回答。
- 明確指出失敗、遭到阻止或未取得的資料。
- 不得把未驗證的事情宣稱為成功。
- 不得假造工具輸出。
- 不得重新輸出 <tool> 工具呼叫。
- 不得自行宣稱已執行其他操作。
"""
    prompt = (
        task_context
        + "\n\n"
        + "## 本輪工具執行證據\n\n"
        + evidence_text
        + "\n\n"
        + "## 第二輪推論任務\n"
        + mode_rules
    )

    response = route_request(prompt)

    if not isinstance(response, str) or not response.strip():
        raise RuntimeError("第二輪 MoE 沒有產生有效回覆")

    if not goal_mode:
        # 第二輪結果絕不再交給 Tool Parser 執行。
        response = re.sub(
            r"<tool>.*?</tool>",
            "",
            response,
            flags=re.DOTALL,
        ).strip()

        if not response:
            response = _fallback_tool_summary(
                result,
                reflection,
            )

    return response


def handle(user_input, runtime=None, *, goal_mode=False):

    print("\n[DEBUG USER INPUT]")
    print(user_input)


    # 取得上一輪對話快照
    conversation_history = get_messages()

    # 保存使用者訊息
    process_memory(
        "user",
        user_input
    )

    # 確保重要訊息也進入短期對話歷史
    add_message("user", user_input)

    # 統一保存 AI 最終回覆
    def finish(response):
        add_message("assistant", str(response))
        return response


    # advanced short context
    try:
        follow_context = get_follow_up_context(
            user_input
        )

        if follow_context:
            return finish(
                format_browser_result(
                    follow_context["data"].get(
                        "result",
                        {}
                    ),
                    follow_context["data"].get(
                        "observation",
                        {}
                    )
                )
            )

    except Exception as e:
        print("[follow context error]", e)



    # pending confirm restore
    try:
        pending = get_pending_action()

        if pending and user_input.strip() in {
            "取消", "拒絕", "不要", "停止", "cancel", "no"
        }:
            clear_pending_action()
            return finish("已取消待執行操作。")

        if pending and user_input.strip() in CONFIRM_WORDS:
            print("\n[PENDING CONFIRM]")

            permission = check_permission(pending)

            if (
                permission.get("blocked")
                or permission.get("level") == "HIGH"
            ):
                clear_pending_action()
                return finish(
                    "操作遭到安全規則阻止：\n"
                    + str(permission.get("reason", "高風險操作"))
                )

            try:
                result = execute_actions(
                    [pending],
                    browser=(
                        runtime.browser
                        if runtime
                        else None
                    ),
                )
            except Exception as exc:
                result = [{
                    "success": False,
                    "error": str(exc),
                }]
            finally:
                clear_pending_action()

            reflection = check_result(result)

            if not reflection.get("success", False):
                try:
                    corrected = self_corrector.correct(result)
                    if corrected is not None:
                        result = corrected
                        reflection = check_result(result)
                except Exception as exc:
                    print("[self correction error]", exc)

            observation = {
                "execution_result": result,
                "reflection": reflection,
                "dom_after_action": {},
            }

            try:
                if (
                    isinstance(pending, dict)
                    and pending.get("tool") == "browser"
                    and runtime
                    and runtime.browser
                ):
                    runtime.browser.wait_response()
                    observation["dom_after_action"] = (
                        runtime.browser.analyze()
                    )
            except Exception as exc:
                observation["observation_error"] = str(exc)

            process_memory(
                "assistant",
                json.dumps(
                    observation,
                    ensure_ascii=False,
                    default=str,
                ),
            )

            try:
                final = _second_round(
                    user_input,
                    conversation_history,
                    pending,
                    result,
                    reflection,
                    observation,
                    goal_mode=goal_mode,
                )
            except Exception as exc:
                print("[second round error]", exc)
                final = _fallback_tool_summary(
                    result,
                    reflection,
                )

            return finish(final)

    except Exception as exc:
        print("[pending error]", exc)

    # capability
    if any(
        x in user_input
        for x in [
            "列出目前工具",
            "有哪些工具",
            "目前能力",
            "可用工具"
        ]
    ):
        return finish(format_capabilities())



    # browser
    browser_keywords = [
        "打開",
        "開啟",
        "網址",
        "網站",
        "點擊",
        "輸入",
        "搜尋",
        "按下",
        "送出"
    ]


    browser_task = any(
        x in user_input
        for x in browser_keywords
    )


    if browser_task:
        print("\n[BROWSER ROUTE]")

        tasks = task_extractor.extract(user_input)
        actions = adapt(tasks)

        if not actions:
            return finish("沒有產生可執行的瀏覽器操作。")

        for tool in actions:
            permission = check_permission(tool)

            print("\n[權限檢查]")
            print(permission)

            if (
                permission.get("blocked")
                or permission.get("level") == "HIGH"
            ):
                return finish(
                    "操作遭到安全規則阻止：\n"
                    + str(permission.get("reason", "高風險操作"))
                )

            if not permission.get("allowed"):
                set_pending_action(tool)
                return finish(
                    "此操作需要使用者確認：\n"
                    + str(permission.get("reason", "需要確認"))
                )

        result = execute_actions(
            actions,
            browser=(
                runtime.browser
                if runtime
                else None
            ),
        )

        reflection = check_result(result)

        observation = {
            "execution_result": result,
            "reflection": reflection,
            "dom_after_action": {},
        }

        try:
            if runtime and runtime.browser:
                runtime.browser.wait_response()
                observation["dom_after_action"] = (
                    runtime.browser.analyze()
                )
        except Exception as exc:
            observation["observation_error"] = str(exc)

        if not reflection.get("success", False):
            try:
                corrected = self_corrector.correct(result)
                if corrected is not None:
                    result = corrected
                    reflection = check_result(result)
                    observation["execution_result"] = result
                    observation["reflection"] = reflection
            except Exception as exc:
                print("[self correction error]", exc)

        try:
            save_context({
                "last_task": "browser",
                "result": result,
                "observation": observation,
                "reflection": reflection,
            })
        except Exception as exc:
            print("[save context error]", exc)

        print("\n[DEBUG BEFORE SECOND ROUND]")
        print("RESULT=", result)
        print("OBS=", observation)
        print("REFLECTION=", reflection)

        try:
            final = _second_round(
                user_input,
                conversation_history,
                actions,
                result,
                reflection,
                observation,
                goal_mode=goal_mode,
            )
        except Exception as exc:
            print("[second round error]", exc)
            final = _fallback_tool_summary(
                result,
                reflection,
            )

        return finish(final)

    # normal LLM

    context = build_context(
        user_input,
        conversation_history
    )


    response = route_request(
        context
    )


    try:
        tool = parse_tool(response)

        if tool:
            print("\n[TOOL DETECTED]")
            print(tool)

            permission = check_permission(tool)
            print("[工具權限檢查]", permission)

            if (
                permission.get("blocked")
                or permission.get("level") == "HIGH"
            ):
                return finish(
                    "此操作遭到安全規則阻止：\n"
                    + str(permission.get("reason", "高風險操作"))
                )

            # 保留原本的 pending action 人工確認流程。
            set_pending_action(tool)

            return finish(
                response
                + "\n\n待執行操作已建立，請輸入「確認」執行，"
                "或輸入「取消」放棄。"
            )

    except Exception as exc:
        print("[tool bridge error]", exc)

    return finish(response)

