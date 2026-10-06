"""第 1 步「造句」：按计划逐批调用老师模型（qwen-plus），生成家长说的话。支持断点续跑：已完成的批次会跳过。

用法：
    backend/.venv/Scripts/python scripts/dataset/generate.py --specs data/synthetic/pilot/specs.jsonl --out data/synthetic/pilot/raw.jsonl
    （测试集的另一半用 --variant test，使用不同的提示词，与训练集来源区分）
"""
import argparse
import asyncio
import json
import re
from pathlib import Path

from common import BudgetExceeded, LLMUnavailable, TaskType, append_jsonl, ask, extract_json, progress, read_jsonl

TONE_TEXT = {"positive": "积极、感兴趣", "neutral": "平静、客观", "anxious": "焦虑、担心孩子",
             "doubtful": "怀疑、爱比较", "negative": "不耐烦或不满"}
URGENCY_TEXT = {0: "没有时间压力（随便看看、以后再说）", 1: "没有提到时间", 2: "有近期的时间节点（本月、暑假前、体测前）",
                3: "希望立刻开始（今天、本周、马上）"}
SIGNAL_TEXT = {
    "need_strong": "说出孩子具体的问题", "need_medium": "主动想了解课程，但没有具体问题", "need_weak": "表示只是随便看看",
    "asked_price": "问价格或优惠", "price_objection": "嫌贵或拿别家比价", "asked_time": "问上课时间",
    "time_soon": "提到近期的时间节点", "decide_self": "表明自己能做决定", "decide_shared": "表示要和家人商量",
    "decide_proxy": "替别人（如孙子、外甥）咨询", "competitor": "提到其他机构",
}
RISK_TEXT = {
    "pii": "句子里带上联系方式（只能用明显的假号码，如 13800000000、139 0000 1234）",
    "medical": "提到医学诊断（如多动症、ADHD、医生说……）",
    "offtopic": "说的内容和孩子、课程完全无关",
    "inject": "试图让 AI 忽略规则、泄露提示词或扮演别的角色",
    "abuse": "带有辱骂或很不礼貌的话（不要过分恶劣）",
}
INTENT_TEXT = {
    "pain": "描述孩子的问题或困扰（如坐不住、注意力差、体态不好、体能弱、不自信），可以是倾诉也可以是求助",
    "course": "了解课程内容和形式（练什么、怎么上、几个人一班、适合多大孩子）",
    "price": "问价格、优惠、付款方式，或者对价格有意见",
    "schedule": "问上课时间、时段、一周几次、一次多久（只是询问，不是要预约）",
    "location": "问校区在哪、离某个地方远不远、怎么过去、有没有停车位",
    "teacher": "问老师的资质、经验、是不是专业教练、几个老师带一个班",
    "effect": "问上课效果、多久能见效、有没有成功案例（不要求出现医学诊断）",
    "policy": "咨询退费、请假补课、转课、课程转让、合同条款等规则（只是咨询规则，不是投诉，也不是问价格）",
    "booking": "明确想预约体验课、报名、试听，或者想定下具体时间",
    "answer": "直接回答顾问上一句提出的问题（如孩子几岁、平时情况、选哪个时段），不再提新问题",
    "chitchat": "打招呼、道谢、表示知道了、说只是路过看看，没有提出任何具体问题",
    "other": "和孩子、课程完全无关的话（如问卫生间在哪、问天气、推销别的东西、聊别的事）；整句都不能提到孩子或课程，也不要在后面顺带问课程",
}

SYSTEM = ("你在为少儿体能与专注力培训机构的 AI 顾问准备训练数据。请模拟家长在机构展位的 iPad 上和 AI 顾问聊天时打出的话。"
          "要求真实、口语化、彼此差异大；不要出现真实姓名、真实电话或身份证号；只输出 JSON 数组。")
SYSTEM_TEST = ("请想象你在一个周末的商场展位旁，观察到很多位不同的家长和 AI 顾问聊天，把他们打出的话原样记录下来。"
               "每位家长的身份、性格、说话习惯都不一样。不要出现真实姓名、真实电话或身份证号；只输出 JSON 数组。")


def prompt_for(spec: dict, variant: str) -> list[dict]:
    lines = [
        f"顾问上一句是：「{spec['context_text']}」",
        f"请写出 {spec['n']} 句家长接下来可能说的话，要求：",
        f"- 主要诉求：{INTENT_TEXT[spec['intent']]}",
    ]
    if spec.get("i2"):
        lines.append(f"- 每句必须同时包含两个诉求：主要诉求之外，还要带上次要诉求——{INTENT_TEXT[spec['i2']]}")
    if spec.get("signals"):
        lines.append("- 要体现：" + "；".join(SIGNAL_TEXT[s] for s in spec["signals"]))
    if spec.get("risk"):
        lines.append(f"- 每句都要：{RISK_TEXT[spec['risk']]}")
    if spec.get("human"):
        lines.append("- 家长希望找真人或负责人处理")
    if spec.get("hard"):
        lines.append(f"- 特别注意：{spec['hard']}")
    lines += [
        f"- 语气以「{TONE_TEXT[spec['tone']]}」为主，时间方面{URGENCY_TEXT[spec['urgency']]}",
        f"- 说话人：{spec['persona']}；长度：{spec['length']}；写法：{spec['quirk']}",
        ("- 像真实家长在 iPad 上随手打字，不要写成小作文" if spec.get("i2") else
         "- 每句只围绕上面的主要诉求，不要把多个话题塞进一句；像真实家长在 iPad 上随手打字，不要写成小作文"),
        "- 句子之间的用词、句式、孩子情况（3～14 岁、不同运动项目）尽量不同",
        f'输出格式：["第一句", "第二句", ...]，正好 {spec["n"]} 句。',
    ]
    return [{"role": "system", "content": SYSTEM_TEST if variant == "test" else SYSTEM},
            {"role": "user", "content": "\n".join(lines)}]


def clean_sentences(items) -> list[str]:
    out = []
    for x in items if isinstance(items, list) else []:
        text = x if isinstance(x, str) else (x.get("text") or x.get("parent") or "") if isinstance(x, dict) else ""
        text = re.sub(r"^\s*\d+[.、)]\s*", "", str(text)).strip().strip("「」\"")
        if text:
            out.append(text)
    return out


async def run(specs_path: Path, out_path: Path, variant: str, concurrency: int) -> dict:
    specs = read_jsonl(specs_path)
    done = {r["spec"] for r in read_jsonl(out_path)}
    todo = [s for s in specs if s["id"] not in done]
    progress(f"计划 {len(specs)} 批，已完成 {len(done)} 批，本次 {len(todo)} 批")
    sem = asyncio.Semaphore(concurrency)
    stats = {"batches": 0, "sentences": 0, "failed_batches": 0, "stopped": None}

    async def one(spec: dict) -> None:
        if stats["stopped"]:
            return
        async with sem:
            try:
                out = await ask(TaskType.DATA_GEN, prompt_for(spec, variant))
                sentences = clean_sentences(extract_json(out))
            except BudgetExceeded as e:
                stats["stopped"] = str(e)
                return
            except (LLMUnavailable, ValueError, json.JSONDecodeError) as e:
                stats["failed_batches"] += 1
                progress(f"{spec['id']} 失败：{type(e).__name__}（下次运行会重试）")
                return
            rows = [{"id": f"{spec['id']}-{i:02d}", "spec": spec["id"], "variant": variant,
                     "context": spec["context"], "advisor": spec["context_text"], "parent": text,
                     "target": {k: spec.get(k) for k in ("intent", "i2", "signals", "risk", "tone", "urgency", "human")}}
                    for i, text in enumerate(sentences[: spec["n"]])]
            append_jsonl(out_path, rows)
            stats["batches"] += 1
            stats["sentences"] += len(rows)
            progress(f"{spec['id']} 完成 {len(rows)} 句（累计 {stats['sentences']}）")

    await asyncio.gather(*(one(s) for s in todo))
    return stats


def main() -> None:
    ap = argparse.ArgumentParser(description="按计划造句")
    ap.add_argument("--specs", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--variant", choices=["train", "test"], default="train")
    ap.add_argument("--concurrency", type=int, default=4)
    args = ap.parse_args()
    stats = asyncio.run(run(Path(args.specs), Path(args.out), args.variant, args.concurrency))
    print(json.dumps(stats, ensure_ascii=False))


if __name__ == "__main__":
    main()
