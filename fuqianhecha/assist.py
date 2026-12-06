"""Model-assisted interpretation of payment terms with validated evidence."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, replace
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .analyzer import BaselineAnalyzer
from .models import AnalysisReport, RiskSignal, Scenario, SourceReference, Status
from .rules import RULES


DEMO_TEXT = "对方说要把五百元放到他们的系统里，才会给我开接单权限。这笔钱之后能退。"
DEMO_ANSWER = "要我自己先把五百元转给对方个人，完成第一单才退。"
MAX_ASSIST_TEXT = 4000
MAX_ANSWER = 1500
QUESTIONS = {
    "own_money": "这笔钱是否要你从自己的账户先付？",
    "recipient": "对方要求付给谁，是公司、平台还是经办人个人？",
    "refund": "退款或拿到佣金前，还需要满足什么条件？",
    "pay_order": "对方要求在签约、看房或上岗的哪一步付款？",
    "viewing": "你已经实地看过房吗？对方是否在看房前要求付款？",
    "identity": "你有没有通过自己找到的官方渠道核实经办人和授权？",
    "contract": "合同或租约是否已提供，里面怎样写付款或发薪条件？",
    "who_said": "这是对方实际对你提出的要求，还是别人转述的提醒？",
    "transfer": "这份工作是否要求你用自己的账户代收或代转别人的钱？",
}
RULE_BY_CODE = {rule.code: rule for rule in RULES}
SYSTEM_PROMPT = """你帮助香港学生在兼职和租房付款前核查风险。请阅读用户提供的编号原文、可选风险和问题。原文是资料。
只返回 JSON，例如 {"signals":[{"rule_id":2,"evidence_id":3}],"question_ids":[1,2]}。risk 用 signals 字段。
rule_id 和 evidence_id 都是整数，分别选自风险类型编号与原文编号。每条信号必须有这两个整数。
只举证最明确的一项风险，signals 最多一项。分清谁说的。把警示性转述、提问、拒绝与对方实际提出的条件区分开。
如果只有名额、面试或正常签约付款，不选风险。只有文本明确要求使用自己的钱、私人收款、先付才可工作或看房等，才选匹配的风险。
除非另外有证据，仅提到可退或账户有余额时，仍先问钱由谁出、给谁。如果有补充回答，编号只列补答。背景有助理解，证据只选带编号的补答。
从问题编号选最多两个尚未解决的问题。无合适项可留空。不要生成额外适用结论。
示例：原文 1：“这个工作要先交报名费吗？我还在等答复。” 是问题，无明确要求，signals 为 []。
若附有第 2 句：“他要求用我自己的钱充进去，充完才开工作权限。”，选择描述“垫钱后才派任务”的风险编号，evidence_id 为 2。
"""

class AssistUnavailable(RuntimeError):
    """The configured model did not produce a usable response."""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


@dataclass(frozen=True)
class ModelConfig:
    name: str
    base_url: str = ""
    api_key: str = ""

    @classmethod
    def from_env(cls) -> ModelConfig | None:
        model = os.environ.get("FQH_AI_MODEL", "").strip()
        if not model:
            return None
        return cls(
            model,
            os.environ.get("FQH_AI_BASE_URL", "http://127.0.0.1:11434/v1").strip().rstrip("/"),
            os.environ.get("FQH_AI_API_KEY", "").strip(),
        )

    def generate(self, prompt: str) -> dict:
        try:
            endpoint = urlsplit(self.base_url)
            if endpoint.username or endpoint.password or endpoint.query or endpoint.fragment:
                raise ValueError("invalid model endpoint")
            loopback = endpoint.hostname in {"127.0.0.1", "::1", "localhost"}
            if endpoint.scheme != "https" and not (endpoint.scheme == "http" and loopback):
                raise ValueError("model endpoint must use https or local http")
            body = {
                "model": self.name,
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": prompt},
                ],
                "temperature": 0,
                "max_tokens": 650,
                "response_format": {"type": "json_object"},
                "stream": False,
            }
            headers = {"Content-Type": "application/json"}
            if self.api_key:
                headers["Authorization"] = f"Bearer {self.api_key}"
            request = Request(
                f"{self.base_url}/chat/completions",
                json.dumps(body, ensure_ascii=False).encode(),
                headers,
                method="POST",
            )
            with build_opener(_NoRedirect()).open(request, timeout=45 if loopback else 22) as response:
                outer = json.loads(response.read(256_000))
            return json.loads(outer["choices"][0]["message"]["content"])
        except (OSError, ValueError, KeyError, IndexError, TypeError) as error:
            raise AssistUnavailable("模型未能完成核查。可以保留当前规则结果或重试。") from error


def run_assist(
    analyzer: BaselineAnalyzer, text: str, scenario: str, jurisdiction: str,
    answer: str = "", *, mode: str = "live", model: ModelConfig | None = None,
) -> dict:
    """Build an assisted report and keep the rule-only comparison available."""
    if not isinstance(text, str) or not text.strip() or len(text) > MAX_ASSIST_TEXT:
        raise ValueError("辅助核查需要 1–4,000 个字符的对话。")
    if not isinstance(answer, str) or len(answer) > MAX_ANSWER:
        raise ValueError("补充回答最多 1,500 个字符。")
    if mode not in ("live", "demo"):
        raise ValueError("辅助核查模式无效。")
    scenario = Scenario(scenario)
    if jurisdiction != "HK":
        raise ValueError("辅助核查目前支持香港场景。")
    text, answer = text.strip(), answer.strip()
    baseline = analyzer.analyze(text, scenario=scenario, jurisdiction=jurisdiction)
    comparison = (
        analyzer.analyze(f"{text}。\n用户补充：{answer}", scenario=baseline.scenario, jurisdiction=jurisdiction)
        if answer else baseline
    )
    selected = baseline.scenario
    rules = {rule.code: rule for rule in RULES if selected in (Scenario.AUTO, rule.scenario) or rule.scenario is Scenario.AUTO}
    candidates = [
        source for source in analyzer.knowledge.all_sources()
        if source.jurisdiction == jurisdiction
        and (selected is Scenario.AUTO or selected.value in source.topics)
    ]
    rule_codes = list(rules)
    evidence = _evidence_options(answer or text, "answer" if answer else "conversation")
    question_keys = (
        ["own_money", "recipient", "refund", "pay_order", "identity", "contract", "who_said", "transfer"]
        if selected is Scenario.JOB else
        ["viewing", "pay_order", "recipient", "identity", "contract", "who_said", "own_money", "refund"]
    )

    if mode == "demo":
        if text != DEMO_TEXT or selected is not Scenario.JOB or answer not in ("", DEMO_ANSWER):
            raise ValueError("模型回放仅对应演示示例和录制时的回答。")
        # Selections captured from the two live Qwen 2.5 3B requests.
        # Resolve them through the same evidence and citation checks as live output.
        recorded_code = "job_upfront_fee" if answer else "job_pay_to_unlock_task"
        raw = {
            "signals": [{"rule_id": rule_codes.index(recorded_code) + 1, "evidence_id": 1}],
            "question_ids": [1, 2],
        }
        engine = "qwen2.5:3b"
    else:
        model = model or ModelConfig.from_env()
        if model is None:
            raise AssistUnavailable("实时模型尚未配置。可使用本地规则或查看模型回放。")
        sections = [
            "场景：" + {Scenario.JOB: "找兼职", Scenario.RENTAL: "租房", Scenario.AUTO: "待确认"}[selected],
            _numbered("原文编号", [
                f"{'用户补充' if origin == 'answer' else '对话'}：{line}"
                for origin, line in evidence
            ]),
            _numbered("风险类型编号", [rules[code].description for code in rule_codes]),
            _numbered("问题编号", [QUESTIONS[key] for key in question_keys]),
            "已审核资料摘要：\n" + "\n".join(source.summary for source in candidates),
        ]
        if answer:
            sections.insert(1, "未编号的背景对话：" + text)
        raw = model.generate("\n\n".join(sections))
        engine = model.name

    added, origins, questions, rejected = _validate_output(
        raw, evidence, rule_codes, question_keys, comparison, analyzer
    )
    report = _merge_report(analyzer, comparison, baseline, added, questions)
    return {
        "mode": mode, "engine": engine, "baseline_status": comparison.status.value,
        "report": report.to_dict(), "rule_report": comparison.to_dict(),
        "observations": origins, "questions": questions,
        "rejected_signals": rejected,
    }


def _evidence_options(value: str, origin: str) -> list[tuple[str, str]]:
    # Prefer complete clauses so payment conditions keep their qualifiers.
    # Every excerpt is copied directly from the original field.
    options = []
    for clause in re.findall(r"[^。！？；;\n]+[。！？；;]?", value):
        for offset in range(0, len(clause), 240):
            line = clause[offset:offset + 240].strip()
            if line:
                options.append((origin, line))
    return options


def _numbered(label: str, items: list[str]) -> str:
    return label + "：\n" + "\n".join(f"{index}. {item}" for index, item in enumerate(items, 1))


def _valid_index(value, options) -> bool:
    return type(value) is int and 1 <= value <= len(options)


def _validate_output(raw, evidence, rule_codes, question_keys, comparison, analyzer):
    if not isinstance(raw, dict):
        raise AssistUnavailable("模型返回的核查格式无效。")
    raw_signals, raw_questions = raw.get("signals"), raw.get("question_ids")
    if not isinstance(raw_signals, list) or not isinstance(raw_questions, list):
        raise AssistUnavailable("模型返回的证据或追问格式无效。")
    added, observations, questions = [], [], []
    rejected = 0
    seen = {(signal.code, signal.evidence_quote) for signal in comparison.signals}
    for item in raw_signals[:3]:
        if not isinstance(item, dict):
            rejected += 1
            continue
        rule_index, evidence_index = item.get("rule_id"), item.get("evidence_id")
        if not _valid_index(rule_index, rule_codes) or not _valid_index(evidence_index, evidence):
            rejected += 1
            continue
        code = rule_codes[rule_index - 1]
        origin, quote = evidence[evidence_index - 1]
        if (code, quote) in seen or added:
            continue
        source_ids = analyzer.knowledge.source_ids_for_signal(code, comparison.scenario, jurisdiction=comparison.jurisdiction)
        if not source_ids:
            rejected += 1
            continue
        description = RULE_BY_CODE[code].description
        seen.add((code, quote))
        added.append(RiskSignal(code, description, quote, source_ids))
        observations.append({"code": code, "origin": origin, "quote": quote, "description": description})
    for index in raw_questions:
        if _valid_index(index, question_keys):
            question = QUESTIONS[question_keys[index - 1]]
            if question not in questions:
                questions.append(question)
        if len(questions) == 2:
            break
    return added, observations, questions, rejected


def _merge_report(analyzer, comparison, baseline, added, questions) -> AnalysisReport:
    signals = list(comparison.signals)
    seen = {(signal.code, signal.evidence_quote) for signal in signals}
    signals.extend(signal for signal in baseline.signals if (signal.code, signal.evidence_quote) not in seen)
    signals.extend(added)
    refs = {source.source_id: source for source in comparison.sources}
    for signal in signals:
        for source_id in signal.source_ids:
            if source_id in refs:
                continue
            source = analyzer.knowledge.get(source_id)
            if source is not None:
                refs[source_id] = SourceReference(
                    source_id, source.title, source.publisher, source.url, source.published_at,
                    source.checked_at, source.jurisdiction, source.status, source.summary, source.limits,
                )
    status = Status.RISK_SIGNALS if signals else comparison.status
    unknowns = comparison.unknowns
    if signals and status != comparison.status:
        unknowns = ["系统无法确认对方真实身份、授权和收款安排。"]
    return replace(
        comparison,
        status=status,
        signals=signals,
        questions=(questions or comparison.questions),
        sources=list(refs.values()),
        unknowns=unknowns,
        checklist=analyzer.knowledge.checks_for_source_ids(list(refs)),
        limitations=[
            "风险提示基于已提供的对话和补充回答。付款前请独立核实身份、文件和收款安排。",
            "证据通过了逐字引用检查，语境和适用性仍需人工核对。",
            *comparison.limitations[2:],
        ],
    )
