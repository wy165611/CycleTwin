"""One bounded read-only turn: classify -> plan -> execute -> summarize."""
from dataclasses import dataclass
import hashlib
import json
from itertools import chain
import os
from pathlib import Path
import re
import stat
from typing import Annotated, Callable, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

import pilot_stats
import sections
from .model import (INTENTS, Intent, Qwen4Router, Router, RejectedCall,
                    UnreliableObservation, OBSERVATION_LABELS, OBSERVATION_TEXTURE,
                    OBSERVATION_VISIBILITY, GENERAL_CONTEXT_MAX_CHARS)
from .conversation import model_history, safe_history_text
from .rag import Library
from .evidence import ASKED, compact, select
from .vision import ImageInput

Dataset = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,47}$")]
DATASET = TypeAdapter(Dataset)
MAX_STEPS = 4
OBSERVE_REQUEST = re.compile(
    r"(?:只|仅)(?:根据|看|依据|基于|观察).{0,12}(?:图|图片|照片|画面)"
    r"|(?:当前|上传|所传|这张|图中|画面中).{0,8}(?:图|图片|照片|画面).{0,12}(?:描述|观察|可见|纹理|裂纹)"
    r"|(?:描述|观察).{0,8}(?:可见|图中|画面|这张|当前|上传).{0,12}(?:路表|路面|纹理|裂纹)"
    r"|图片观察"
    r"|不查询以前(?:的)?道路记录"
    r"|对看不清的内容请说看不清"
)
GENERAL_LABEL = "Qwen4 通用解释 · 未检索到依据"
GENERAL_DISCLAIMER = "非规范引用"
CLARIFY_ANSWER = "你是想了解通用概念，还是要查询具体路况或病害记录？"
GENERAL_FOLLOWUP_MAX_CHARS = 120
GENERAL_CONTEXT_BUDGET = 360
PLAIN_CHAT = re.compile(
    r"你好|您好|嗨|哈喽|hello|hi\b|hey\b|早上好|上午好|中午好|下午好|晚上好|"
    r"晚安|早安|谢谢|多谢|感谢|辛苦了|再见|拜拜|在吗|你叫什么|你是谁|"
    r"你能做什么|你会什么|很高兴认识你",
    re.IGNORECASE,
)
AMBIGUOUS_ROAD_TOPIC = re.compile(
    r"路|桥梁|隧道|边坡|挡墙|涵洞|沥青|水泥|混凝土|土石|病害|坑槽|车辙|裂缝|"
    r"龟裂|坍塌|塌陷|唧泥|拥包|沉陷|翻浆|松散|泛油|磨光|剥落"
)
GENERAL_CUE = re.compile(
    r"是什么|啥意思|是啥|什么叫|什么是|何谓|定义|概念|含义|指的是|是指|"
    r"原理|机理|机制|成因|形成|为什么|为何|区别|差异|相同点|不同点|联系|分类|"
    r"类型|种类|特征|特点|表现|作用|影响|危害|原因|因素|"
    r"(?:请|麻烦)?(?:简要|简单)?(?:介绍|解释|说明|讲讲|说说|谈谈)(?:一下)?"
)
# This is only a cheap prefilter. The Qwen4 structured judgment makes the final
# decision; a false positive here is never allowed to turn into an explanation.
GENERAL_BLOCK = re.compile(
    r"标准|规范|规程|条文|规定|条款|[0-9０-９]|"
    r"限值|阈值|上限|下限|最大值|最小值|标准值|数值|取值|参数|指标|容许|允许|"
    r"多少|几(?:毫米|厘米|分米|米|个|年|天|级|种|类)|多(?:厚|宽|深|高|大|长|重)|"
    r"强度|压实度|厚度|宽度|深度|坡度|温度|配合比|配比|标号|"
    r"施工|修补|修复|维修|养护|处置|处治|灌缝|摊铺|碾压|加固|改造|方案|工艺|工序|"
    r"做法|措施|建议|步骤|流程|怎么(?:办|做|处理|修|补)|如何(?:做|处理|修|补)|"
    r"应该(?:怎么|如何)|需不需要|要不要|能不能|能否|可不可以|是否应该|"
    r"路段|国道|省道|县道|乡道|高速公路|高速|具体道路|哪条路|哪一段|桩号|里程|现场|"
    r"路口|交叉口|桥梁|隧道|"
    r"(?:某|这|那|该|哪)(?:条|段|个)?(?:路|路段|公路|道路)|本(?:条|段)?(?:路|路段|道路|公路)|"
    r"等级|评级|评定|严重度|风险|事故|安全|寿命|承载力|可靠度|"
    r"轨迹|数据|记录|表格|文件|数据库|授权|权限|查询|检索|调用|工具|统计|计算|"
    r"给出|列出|告诉我|帮我|查一下|找一下|下载|导出|原始|上传|附件|"
    r"图片|照片|图像|视频|影像|画面|巡检|测速|速度|越线|减速|骑行|镜头|无人机|观察|"
    r"另外|顺便|同时|还要|再帮|除此之外|外加|并且|以及"
)
_RECORD_REQUEST = re.compile(
    r"查询|查找|查一下|查一查|查查|检索|调阅|调取|查看|列出|罗列|统计|汇总|"
    r"报告|记录|数据|表格|清单|明细|哪(?:条|段|个|些)?路|路段|桩号|里程|"
    r"数据集|授权|权限|现场|实际路况|真实路况"
)
_CITATION_REQUEST = re.compile(
    r"出处|来源|引用|引自|原文|文献|资料|页码|第\s*[0-9０-９一二三四五六七八九十零〇两]+\s*页|"
    r"谁说的|有(?:没有|什么)?依据|依据(?:是什么|在哪)|证据"
)
_FOLLOWUP_START = re.compile(
    r"^\s*(?:那么|那|这|它|其|还有|另外|但|可是|不过|然而|而且|所以|既然|如果|要是|换成)"
)
_FOLLOWUP_END = re.compile(r"(?:呢|吗|呀|啊|吧|嘛)\s*[？?。.!！]*\s*$")
_FOLLOWUP_WORD = re.compile(
    r"也(?:会|能|有|是|算|叫|属|可以|可能|这样|一样|常见|存在)|"
    r"还(?:会|能|有|是|算|可以|存在)|"
    r"又(?:会|是|有|要|怎么|怎样)|同样|一样|照这样|这种情况|这种|那个|这个|"
    r"但是|可是|不过|然而|而且|所以|仍然|依然"
)
_GENERIC_TOPIC_GRAMS = frozenset({
    "什么", "是什", "么是", "怎么", "如何", "为何", "哪个", "哪些", "可以", "是否",
    "这个", "那个", "这样", "那样", "一下", "一种", "有哪", "是怎", "怎样", "么样",
    "定义", "概念", "原理", "成因", "原因", "区别", "差异", "联系", "分类", "类型",
    "种类", "特征", "特点", "表现", "作用", "影响", "危害", "因素", "路面", "道路",
    "公路", "病害", "说明", "解释", "介绍", "请问", "知道", "一个", "还有", "但是",
    "可是", "不过", "然后", "如果", "因为", "所以", "问题", "我们", "你们", "它们",
    "就是", "主要", "一般", "通常", "么病",
})
STANDARD_TERMS = ("条文", "规范", "标准")
_STANDARD = r"(?:条文|规范|标准)"
_STANDARD_GROUP = (_STANDARD + r"(?:\s*(?:或者|或|以及|还有|和|及|与|、|/)\s*" +
                   _STANDARD + r")*")
_NEGATION = (r"(?:(?<!要)不要|不用|不必|不需要|不须|无需|不准|不许|禁止|"
             r"(?<![特分差告级类性识区])别|勿|不)")
_LOOKUP = r"(?:查询|检索|查阅|参考|依据|查|看|用|调用|找|翻|读|问)"
_NEGATED_STANDARD = re.compile(
    _NEGATION + r"\s*(?:再|去|任何|相关|这些|那些|所有)*\s*" + _LOOKUP + r"?\s*"
    r"(?:任何|相关|这些|那些|所有)*\s*" + _STANDARD_GROUP
)
_STANDARD_NEGATED_AFTER = re.compile(
    _STANDARD_GROUP + r"\s*(?:也|都|就|全|直接)?\s*" + _NEGATION +
    r"\s*(?:再|去)?\s*" + _LOOKUP
)
_SPEED_MEASURE = (
    r"(?:测速|(?:测|计算|统计|估算|推算|换算)(?:量|定|算|出)?(?:骑行|自行车|车辆)?速度|"
    r"(?:骑行|自行车|车辆)速度(?:测量|测定|检测|估计|计算|统计|估算))"
)
_SPEED_MEDIA = r"(?:照片|图片|影像|视频|抽帧|抓拍|截图|画面|镜头|摄像|轨迹)"
_SPEED_MODAL = (
    r"(?:能不能|能否|可不可以|是否可以|是否适合|适不适合|是否可|是否能够|"
    r"能用于|可用于|可以用于|能够用于|适合用于|适合用来|能用来|可以用来|"
    r"适用于|能够|可以|能|可|适合|适用|可行)"
)
_SPEED_CAPABILITY = re.compile(
    _SPEED_MODAL + r".{0,14}" + _SPEED_MEASURE + r"|" +
    _SPEED_MEASURE + r".{0,14}" + _SPEED_MODAL
)
_SPEED_NEEDS = re.compile(
    _SPEED_MEASURE + r".{0,20}(?:需要|需|要求|依据|靠).{0,24}"
    r"(?:视频|照片|图片|影像|抽帧|证据|数据|资料|素材|帧|条件|设备|器材)"
)
_SPEED_ACTION = r"(?:统计|计算|估算|推算|换算|测算|测定|测量|估计)"
_SPEED_REQUEST_START = re.compile(
    r"^(?:请|麻烦|帮忙|帮我|给我|劳驾|请你|麻烦你|请您|" + _SPEED_ACTION + r")"
)
_SPEED_SOURCE_START = re.compile(r"^(?:根据|基于|依据|按照|按|用|利用|对|针对|结合|从)")
_SPEED_QUESTION = re.compile(
    r"是否|能否|能不能|可不可以|适不适合|是否适合|可以|适合用来|能用来|可以用来|"
    r"能用于|可用于|可行|适合|适用"
)
OBSERVATION_TEXTURE_TEXT = {
    "均匀平整": "路表纹理均匀平整",
    "颗粒状": "可见颗粒状路表纹理",
    "斑驳粗糙": "路表纹理斑驳粗糙",
    "看不清": "路表纹理看不清",
    "不适用": "画面未显示可辨认的道路表面",
}


class Previous(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    question: str = Field(min_length=1, max_length=500)
    dataset: Dataset | None = None
    intent: Intent | Literal["image_observation"]


class GeneralContext(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    question: str = Field(min_length=1, max_length=GENERAL_CONTEXT_MAX_CHARS)


class Turn(Previous):
    previous: Previous | None = None
    intent: Intent | Literal["auto", "image_observation"] = "auto"
    image: ImageInput | None = None
    general_context: GeneralContext | None = None


class Parameters(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    offset_m: float = Field(gt=0)
    slowdown: float = Field(gt=0, le=1)
    crossing_rate: float = Field(gt=0, le=1)
    missing_warn: float = Field(gt=0, le=1)


class Result(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["ok", "no_evidence", "unavailable", "not_implemented", "error"]
    data: dict = Field(default_factory=dict)


@dataclass(frozen=True)
class Context:
    library: Library
    root: Path
    allowed: tuple[str, ...]
    params: Parameters | None = None
    router: Router | None = None
    video_lookup: Callable | None = None

    def read(self, dataset, suffix):
        DATASET.validate_python(dataset)
        if dataset not in self.allowed or suffix not in (".road.json", ".pilot.jsonl"):
            raise ValueError("dataset not authorized")
        parent = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fd = os.open(dataset + suffix, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=parent)
        finally:
            os.close(parent)
        with os.fdopen(fd, "rb") as stream:
            meta = os.fstat(fd)
            if not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1:
                raise ValueError("unsafe input")
            raw = stream.read(16 * 1024 * 1024 + 1)
        if len(raw) > 16 * 1024 * 1024:
            raise ValueError("dataset too large")
        return raw.decode("utf-8-sig"), hashlib.sha256(raw).hexdigest()


def retrieve(ctx, turn):
    hits = ctx.library.search(turn.question)
    citations, reason = select(ctx.library, turn.question, hits)
    return Result(status="ok" if citations else "no_evidence",
                  data={"citations": citations, "reason": reason})


def distress(ctx, turn):
    raw, digest = ctx.read(turn.dataset, ".road.json")
    request = sections.Request.model_validate(json.loads(raw, object_pairs_hook=sections.unique_keys))
    if any(d.road_id != request.road.road_id or d.frame_id != request.road.frame_id
           for d in request.distresses) or len({d.distress_id for d in request.distresses}) != len(request.distresses):
        raise ValueError("inconsistent road records")
    items = [dict(id=d.distress_id, kind=d.kind, shape="bbox_proxy" if d.bbox_proxy else "contour",
                  source=d.source, grade=d.scale.grade) for d in request.distresses]
    return Result(status="ok", data=dict(road=request.road.road_id, source=request.road.source,
                                         scenario=request.scenario_id, sha256=digest,
                                         count=len(items), records=items[:50]))


def cycling(ctx, turn):
    raw, digest = ctx.read(turn.dataset, ".pilot.jsonl")
    rows = pilot_stats.observations(raw.splitlines())
    first = next(rows, None)
    if not first:
        return Result(status="no_evidence")
    if first.source == "manual" and not ctx.params:
        return Result(status="unavailable", data={"reason": "manual_parameters_required"})
    data = pilot_stats.aggregate(chain([first], rows),
                                 ctx.params.model_dump() if ctx.params else pilot_stats.DEMO)
    data["sha256"] = digest
    return Result(status="ok" if data["cohort"]["included"] else "no_evidence", data=data)


def reserved(ctx: Context, turn: Turn) -> Result:
    return Result(status="not_implemented")


TOOLS = {"knowledge": retrieve, "distress": distress, "cycling": cycling,
         "risk": reserved, "simulation": reserved, "optimization": reserved}


def observation_requested(question):
    return bool(OBSERVE_REQUEST.search(question))


def standard_requested(question):
    """Keep real clause/style requests local without treating an excluded norm word as one."""
    if ASKED.search(compact(question)):
        return True
    remaining = _NEGATED_STANDARD.sub("", question)
    remaining = _STANDARD_NEGATED_AFTER.sub("", remaining)
    return any(word in remaining for word in STANDARD_TERMS)


def citation_requested(question):
    """An explicit source/quote lookup must still go through the evidence guard."""
    return bool(_CITATION_REQUEST.search(question))


def _explicit_speed_stats_request(question):
    """A direct request to compute speed, even with a polite '可以吗' tail."""
    measure = re.search(_SPEED_MEASURE, question)
    if measure is None or not re.search(_SPEED_ACTION, question[:measure.end()]):
        return False
    if not (_SPEED_REQUEST_START.match(question) or _SPEED_SOURCE_START.match(question)):
        return False
    if _SPEED_QUESTION.search(question[:measure.start()]):
        return False
    return not re.search(r"是否|能否|适不适合|是否适合", question[measure.end():])


def speed_method_requested(question):
    """Local method/evidence questions about using inspection imagery for speed; never stats."""
    text = compact(question)
    if _explicit_speed_stats_request(text):
        return False
    if not re.search(_SPEED_MEASURE, text):
        return False
    return bool((re.search(_SPEED_MEDIA, text) and _SPEED_CAPABILITY.search(text))
                or _SPEED_NEEDS.search(text))


def reliable_observation(data):
    if not isinstance(data, dict) or set(data) != {
            "surface_visibility", "surface_texture", "continuous_crack"}:
        return False
    return (data["surface_visibility"] in OBSERVATION_VISIBILITY
            and data["surface_texture"] in OBSERVATION_TEXTURE
            and data["continuous_crack"] in OBSERVATION_LABELS)


def _topic_grams(text):
    for run in re.findall(r"[A-Za-z0-9]{2,}|[\u3400-\u4dbf\u4e00-\u9fff]+", text.lower()):
        if run.isascii():
            yield run
            continue
        for i in range(len(run) - 1):
            gram = run[i:i + 2]
            if gram not in _GENERIC_TOPIC_GRAMS:
                yield gram


def _context_followup_relevant(question, recent_question):
    if not recent_question:
        return False
    if _FOLLOWUP_START.search(question) or _FOLLOWUP_END.search(question) or _FOLLOWUP_WORD.search(question):
        return True
    haystack = question.lower()
    return any(gram in haystack for gram in _topic_grams(recent_question))


def general_followup_requested(question, recent_question):
    """A short, safe follow-up to a recent general explanation; never data access."""
    if (not recent_question or len(question) > GENERAL_FOLLOWUP_MAX_CHARS
            or not _context_followup_relevant(question, recent_question)):
        return False
    if GENERAL_BLOCK.search(question) or _RECORD_REQUEST.search(question):
        return False
    if citation_requested(question):
        return False
    if observation_requested(question) or standard_requested(question):
        return False
    return not speed_method_requested(question)


def general_concept_requested(question, recent_question=None):
    """Only a text-only, single, general concept/principle request may reach the gate."""
    if GENERAL_BLOCK.search(question) or _RECORD_REQUEST.search(question):
        return False
    if citation_requested(question):
        return False
    if observation_requested(question) or standard_requested(question):
        return False
    if speed_method_requested(question):
        return False
    return bool(GENERAL_CUE.search(question)
                or general_followup_requested(question, recent_question))


def recent_general_question(turn, history=None):
    """Return only the short question from a successful last turn; no results or metadata."""
    context = turn.general_context
    if (turn.intent != "auto" or turn.image is not None or turn.previous is not None
            or turn.question in ("再查一次", "重复上次")):
        return None
    if context is None and history:
        last = history[-1]
        if (isinstance(last, dict) and last.get("kind") == "chat"
                and last.get("general") is True):
            question = last.get("question")
            if safe_history_text(question) and len(question) <= GENERAL_CONTEXT_MAX_CHARS:
                context = GeneralContext(question=question)
    if context is None:
        return None
    return context.question


def recent_general_answer(history, question):
    """Return only the answer matching the latest short general chat turn."""
    if not history:
        return None
    last = history[-1]
    if (isinstance(last, dict) and last.get("kind") == "chat"
            and last.get("general") is True and last.get("question") == question
            and isinstance(last.get("answer"), str) and last["answer"]):
        return last["answer"]
    return None


def _clarify_result():
    return dict(intent="knowledge", routing="clarify", plan=[], events=[], status="no_evidence",
                answer=CLARIFY_ANSWER)


def observe_image(ctx, turn):
    if not isinstance(ctx.router, Qwen4Router):
        return Result(status="unavailable", data={"reason": "observation_disabled"})
    if turn.image is None:
        return Result(status="unavailable", data={"reason": "image_missing"})
    try:
        observation = ctx.router.observe(turn.question, turn.image.uri())
    except UnreliableObservation:
        return Result(status="unavailable", data={"reason": "observation_unreliable"})
    except Exception:
        return Result(status="unavailable", data={"reason": "observation_unavailable"})
    if not reliable_observation(observation):
        return Result(status="unavailable", data={"reason": "observation_unreliable"})
    visibility = observation["surface_visibility"]
    texture = observation["surface_texture"]
    crack = observation["continuous_crack"]
    if visibility == "非道路":
        texture, crack = "不适用", "无法判断"
    elif visibility in ("模糊", "无法辨认"):
        texture, crack = "看不清", "无法判断"
    elif visibility == "清晰路表" and texture == "不适用":
        return Result(status="unavailable", data={"reason": "observation_unreliable"})
    return Result(status="ok", data={
        "surface_visibility": visibility,
        "surface_texture": texture,
        "crack_status": crack,
        "notice": "图片观察（不是检测或量测）",
    })


def classify(ctx, turn, history=None):
    if turn.intent == "image_observation":
        return "image_observation", "explicit"
    if turn.intent != "auto":
        return turn.intent, "explicit"
    if standard_requested(turn.question):
        return "knowledge", "rules"
    if isinstance(ctx.router, Qwen4Router) and citation_requested(turn.question):
        return "knowledge", "rules"
    if speed_method_requested(turn.question):
        return "knowledge", "rules"
    if turn.image is not None and observation_requested(turn.question):
        return "image_observation", "model" if isinstance(ctx.router, Qwen4Router) else "rules"
    if ctx.router:
        try:
            if turn.image is not None:
                selected = ctx.router.classify(turn.question, turn.image.uri())
            elif isinstance(ctx.router, Qwen4Router):
                selected = ctx.router.classify(turn.question, history=model_history(history))
            else:
                selected = ctx.router.classify(turn.question)
            if selected == "chat":
                return "chat", "model"
            return INTENTS.validate_python(selected), "model"
        except RejectedCall:
            raise
        except Exception:
            return "knowledge", "model_unavailable"
    for name, words in [
        ("simulation", ("仿真", "模拟")), ("optimization", ("优化", "预算", "排序")),
        ("risk", ("风险评估", "事故概率")), ("draft", ("报告", "建议", "草稿")),
        ("knowledge", ("文献", "规范", "标准", "论文", "依据", "照片", "测速")),
        ("cycling", ("骑行", "统计", "减速", "越线")),
        ("distress", ("查询", "病害", "坑槽", "裂缝")),
    ]:
        if any(word in turn.question for word in words):
            return name, "rules"
    return "knowledge", "rules"


def summarize(name, result):
    if name == "image_observation":
        if result.status == "ok":
            data = result.data
            status = data["crack_status"]
            if status == "疑似可见裂纹":
                detail = OBSERVATION_TEXTURE_TEXT[data["surface_texture"]] + "；可见疑似连续线状裂纹"
            elif status == "未见明显裂纹":
                detail = OBSERVATION_TEXTURE_TEXT[data["surface_texture"]] + "；未见明显连续裂纹"
            else:
                detail = OBSERVATION_TEXTURE_TEXT[data["surface_texture"]] + \
                    "；无法确认是否存在连续裂纹（看不清或无法判断）"
            return (
                f"图片观察（不是检测或量测）：{status}\n"
                f"可见描述：{detail}\n"
                "说明：仅基于当前上传图片的可见观察，不是检测或量测，不查询道路记录或本地文献，"
                "不提供尺寸量测或工程处置建议。"
            )
        return {
            "image_missing": "图片观察需要先上传一张当前图片；模型未收到图片，未生成观察结果。",
            "observation_disabled": "当前未启用 Qwen4 图片观察模式，未生成观察结果。",
            "observation_unavailable": "图片观察服务不可用或超时，未生成观察结果；不会用道路记录或本地文献代替图片观察。",
            "observation_unreliable": "模型返回的图片观察结果不可靠，未生成观察结果。",
        }.get(result.data.get("reason"), "图片观察未能完成，未生成观察结果。")
    if name == "knowledge" and result.status == "no_evidence":
        message = "没有足够依据。"
        if result.data["reason"] in ("body_required", "commentary"):
            message += "未确认匹配的条文正文，条文说明或目录不能代替正文。"
        return message
    if result.status == "unavailable" and result.data.get("reason") == "preview":
        return "该视频仅完成抽帧，尚未运行病害模型。"
    if result.status == "unavailable" and result.data.get("reason") == "unlinked":
        return "该视频未关联骑行观测，不能根据病害检测推算骑行行为。"
    if result.status != "ok":
        return {"no_evidence": "没有找到足够证据，无法作答。",
                "unavailable": "缺少授权数据或所需参数。",
                "not_implemented": "该工具尚未实现，未生成计算结果。",
                "error": "读取或校验失败，请检查本地资料格式和权限。"}[result.status]
    data = result.data
    if name == "knowledge":
        hit = data["citations"][0]
        return f"原文摘录见《{hit['document']}》第 {hit['page']} 页。请核对适用范围，未经模型验证。"
    if name == "distress" and data.get("video"):
        source = "合成联调" if data["source"] == "synthetic" else "视频识别"
        return (f"{source}保留 {data['count']} 条病害候选，已人工确认 {data['confirmed']} 条。"
                "按相邻帧合并，可能重复或漏检，不能作为实际病害处数。")
    if name == "distress":
        return f"道路 {data['road']} 的输入含 {data['count']} 条病害记录。仅列前 50 条，未作严重度判定。"
    if name == "cycling":
        metric = data["metrics"]["crossing"]
        rate = "不可判定" if metric["rate"] is None else f"{metric['rate']:.2%}"
        return (f"纳入 {data['cohort']['included']} 人。越线可判定 {metric['denominator']} 人，"
                f"未知 {metric['unknown']} 人，越线率 {rate}。请同时查看缺失率及上下界。")
    return data["text"]


def draft(steps):
    lines = ["养护核查草稿 · 仅供人工复核"]
    for i, (key, result) in enumerate(steps.items(), 1):
        if result.status != "ok":
            continue
        if key == "knowledge":
            lines.append(f"[{i}] 原文摘录 {len(result.data['citations'])} 段，须核对原文适用性。")
        else:
            lines.append(f"[{i}] {result.data['source']} · " + summarize(key, result))
    if len(lines) == 1:
        return Result(status="no_evidence")
    lines.append("建议先核实病害轮廓、尺度及观测缺失情况。各项证据未验证关联，不能据此决定施工或安全等级。")
    return Result(status="ok", data={"text": "\n".join(lines)})


def ask(ctx: Context, turn: Turn, history=None, last_tool=None):
    history = list(history or ())
    prior = turn.previous
    if (prior is None and last_tool is not None and turn.intent == "auto"
            and turn.image is None):
        try:
            prior = Previous.model_validate(last_tool)
        except (ValueError, TypeError):
            prior = None
    recent_question = None
    recent_answer = None
    contextual = False
    if (turn.intent == "auto" and turn.image is None and turn.question in ("再查一次", "重复上次")
            and prior and prior.dataset == turn.dataset):
        intent, routing = prior.intent, "context"
        turn = turn.model_copy(update={"question": prior.question})
    else:
        candidate_context = recent_general_question(turn, history)
        if (candidate_context
                and len(turn.question) + len(candidate_context) <= GENERAL_CONTEXT_BUDGET):
            recent_question = candidate_context
        if recent_question and general_followup_requested(turn.question, recent_question):
            contextual = True
            recent_answer = recent_general_answer(history, recent_question)
            intent, routing = "chat", "followup"
        else:
            recent_question = None
            if (turn.intent == "auto" and turn.image is None
                    and isinstance(ctx.router, Qwen4Router)
                    and general_concept_requested(turn.question)):
                # The existing concept guard excludes requests for evidence, data
                # and images. Don't let a tool classifier reject a direct answer.
                intent, routing = "chat", "model"
            else:
                try:
                    intent, routing = classify(ctx, turn, history)
                except RejectedCall:
                    return dict(intent=None, routing="rejected", plan=[], events=[], status="error",
                                answer="模型返回的工具请求无效，未执行任务。")
    if turn.intent == "auto" and turn.image is None and intent == "chat":
        if (isinstance(ctx.router, Qwen4Router)
                and general_concept_requested(turn.question, recent_question)):
            try:
                explanation = ctx.router.general_explanation(
                    turn.question, context=recent_question if contextual else None,
                    context_answer=recent_answer if contextual else None,
                    history=model_history(history))
            except Exception:
                explanation = None
            if explanation is None:
                return dict(intent="chat", routing=routing, plan=[], events=[],
                            status="no_evidence", answer="没有足够依据。")
            result = dict(
                intent="chat", routing=routing, plan=[], events=[], status="ok",
                answer=explanation,
                general_explanation={
                    "label": GENERAL_LABEL, "disclaimer": GENERAL_DISCLAIMER,
                    "text": explanation,
                },
            )
            if len(turn.question) <= GENERAL_CONTEXT_MAX_CHARS:
                result["general_context"] = {"question": turn.question}
            return result
        blocked = (GENERAL_BLOCK.search(turn.question)
                   or _RECORD_REQUEST.search(turn.question)
                   or citation_requested(turn.question)
                   or observation_requested(turn.question)
                   or standard_requested(turn.question)
                   or speed_method_requested(turn.question))
        if blocked:
            return _clarify_result()
        # A bare road statement or term such as “水泥路坍塌” is ambiguous without
        # context: ask whether the user means the concept or a road record. Ordinary
        # chat on another topic is still answered directly.
        if (turn.question in ("再查一次", "重复上次")
                or (AMBIGUOUS_ROAD_TOPIC.search(turn.question)
                    and not PLAIN_CHAT.search(turn.question))):
            return _clarify_result()
        try:
            answer = ctx.router.chat(turn.question, history=model_history(history))
        except Exception:
            answer = None
        if answer is None:
            return _clarify_result()
        return dict(intent="chat", routing=routing, plan=[], events=[],
                    status="ok", answer=answer)
    if (not contextual and turn.intent == "auto" and turn.image is None
            and intent == "distress" and routing == "model"
            and not _RECORD_REQUEST.search(turn.question)):
        if general_concept_requested(turn.question):
            intent = "knowledge"
        else:
            return _clarify_result()
    plan = ["knowledge", "distress", "cycling", "draft"] if intent == "draft" else [intent]
    if len(plan) > MAX_STEPS:
        raise ValueError("step limit")
    steps = {}
    for key in plan:
        try:
            if key == "image_observation":
                result = observe_image(ctx, turn)
            elif key == "draft":
                result = draft(steps)
            elif key in ("distress", "cycling") and turn.dataset not in ctx.allowed:
                if ctx.video_lookup is not None:
                    result = ctx.video_lookup(ctx, key, turn)
                else:
                    result = Result(status="unavailable", data={"reason": "select_authorized_dataset"})
            else:
                result = TOOLS[key](ctx, turn)
            if key == "knowledge" and contextual and result.status != "ok":
                followup_turn = turn.model_copy(
                    update={"question": turn.question + " " + recent_question})
                result = TOOLS["knowledge"](ctx, followup_turn)
        except FileNotFoundError:
            result = Result(status="unavailable", data={"reason": "missing_input"})
        except Exception:
            result = Result(status="error")
        steps[key] = result
    if intent == "image_observation":
        observation = steps["image_observation"]
        if observation.status == "ok":
            routing = "model"
        elif observation.data.get("reason") == "image_missing":
            routing = "explicit" if turn.intent == "image_observation" else "rules"
        elif isinstance(ctx.router, Qwen4Router):
            routing = "model_unavailable"
        else:
            routing = "explicit" if turn.intent == "image_observation" else "rules"
    general = None
    answer = summarize(intent, steps[intent])
    if (intent == "knowledge" and routing in ("model", "explicit")
            and steps["knowledge"].status == "no_evidence"
            and turn.image is None and general_concept_requested(turn.question, recent_question)
            and isinstance(ctx.router, Qwen4Router)):
        try:
            explanation = ctx.router.general_explanation(
                turn.question, context=recent_question if contextual else None,
                context_answer=recent_answer if contextual else None,
                history=model_history(history))
        except Exception:
            explanation = None
        if explanation:
            general = {"label": GENERAL_LABEL, "disclaimer": GENERAL_DISCLAIMER,
                       "text": explanation}
            answer = explanation
    if (not general and intent == "knowledge" and routing == "model"
            and turn.intent == "auto" and turn.image is None
            and steps["knowledge"].status == "no_evidence"
            and not general_concept_requested(turn.question, recent_question)
            and not _RECORD_REQUEST.search(turn.question)
            and not standard_requested(turn.question)
            and not observation_requested(turn.question)
            and not speed_method_requested(turn.question)):
        routing = "clarify"
        answer = CLARIFY_ANSWER
    events = [dict(tool=k, **v.model_dump(mode="json")) for k, v in steps.items()]
    result = dict(intent=intent, routing=routing, plan=plan, events=events,
                  answer=answer, status=steps[intent].status)
    if general:
        result["general_explanation"] = general
        if len(turn.question) <= GENERAL_CONTEXT_MAX_CHARS:
            result["general_context"] = {"question": turn.question}
    return result
